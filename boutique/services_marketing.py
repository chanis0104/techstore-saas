from decimal import Decimal, InvalidOperation
import logging
from datetime import timedelta
from typing import Any

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .crypto_fb import TokenEncryptionError, dechiffrer_token_fb
from .models import ProfilBoutique, Produit, TacheMarketing

logger = logging.getLogger(__name__)

GRAPH_API_VERSION = (
    getattr(settings, "FACEBOOK_GRAPH_VERSION", "v27.0") or "v27.0"
).strip() or "v27.0"
FACEBOOK_TIMEOUT_SECONDS = 15

TYPE_FACEBOOK = "FACEBOOK"
STATUT_PLANIFIE = "PLANIFIE"
STATUT_EN_COURS = "EN_COURS"
STATUT_TERMINE = "TERMINE"
STATUT_ECHEC = "ECHEC"


class MarketingServiceError(Exception):
    """Erreur métier ou API lors d'une opération marketing."""


def _formater_prix_fcfa(prix: Any) -> str:
    if prix is None or prix == "":
        return ""
    texte = str(prix).strip()
    if "FCFA" in texte.upper():
        return texte
    try:
        montant = Decimal(texte.replace(" ", "").replace(",", "."))
        entier = f"{int(montant):,}".replace(",", " ")
        return f"{entier} FCFA"
    except (InvalidOperation, ValueError):
        return f"{texte} FCFA"


def _valider_config_facebook(boutique: ProfilBoutique) -> tuple[str, str]:
    page_id = (getattr(boutique, "facebook_page_id", "") or "").strip()
    token_stocke = (getattr(boutique, "facebook_page_token", "") or "").strip()
    if not page_id or not token_stocke:
        raise MarketingServiceError(
            "Page Facebook ou jeton d'accès manquant sur le profil boutique."
        )
    try:
        page_token = dechiffrer_token_fb(token_stocke)
    except TokenEncryptionError as exc:
        raise MarketingServiceError(str(exc)) from exc

    if not page_token:
        raise MarketingServiceError(
            "Jeton d'accès Facebook vide après déchiffrement."
        )
    return page_id, page_token


def _construire_message_tache(tache: TacheMarketing) -> str:
    contenu = (tache.contenu or "").strip()
    titre = (tache.titre or "").strip()

    if contenu and titre and titre.lower() not in contenu.lower():
        message = f"{titre}\n\n{contenu}"
    else:
        message = contenu or titre

    slug_boutique = (getattr(tache.boutique, "slug", "") or "").strip()
    if tache.produit_id and slug_boutique:
        url_catalogue = f"https://techstore.casa/b/{slug_boutique}/"
        if url_catalogue not in message:
            message = f"{message}\n\n{url_catalogue}".strip()

    return message


def _publier_sur_facebook(boutique: ProfilBoutique, tache: TacheMarketing) -> str:
    page_id, page_token = _valider_config_facebook(boutique)
    message = _construire_message_tache(tache)
    if not message:
        raise MarketingServiceError("Le contenu de la publication est vide.")

    endpoint = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{page_id}/feed"
    payload: dict[str, Any] = {
        "message": message,
        "access_token": page_token,
    }

    try:
        response = requests.post(
            endpoint,
            data=payload,
            timeout=FACEBOOK_TIMEOUT_SECONDS,
        )
        data = response.json() if response.content else {}
    except requests.RequestException as exc:
        raise MarketingServiceError(f"Erreur réseau Facebook : {exc}") from exc
    except ValueError as exc:
        raise MarketingServiceError("Réponse Facebook invalide (JSON).") from exc

    if response.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        erreur = data.get("error", {}) if isinstance(data, dict) else {}
        msg = erreur.get("message") or f"HTTP {response.status_code}"
        raise MarketingServiceError(f"Échec Graph API Facebook : {msg}")

    return str(data.get("id") or "")


def _executer_une_tache(
    tache: TacheMarketing,
    *,
    mode_manuel: bool = False,
    forcer_publication: bool = False,
) -> bool:
    with transaction.atomic():
        tache_verrouillee = (
            TacheMarketing.objects.select_for_update(of=("self",))
            .select_related("boutique", "produit")
            .get(pk=tache.pk)
        )
        if tache_verrouillee.statut in (STATUT_EN_COURS, STATUT_TERMINE):
            return False

        boutique = tache_verrouillee.boutique
        tache_verrouillee.statut = STATUT_EN_COURS
        tache_verrouillee.erreur_log = ""
        tache_verrouillee.save(update_fields=["statut", "erreur_log"])

    try:
        if tache_verrouillee.type_tache != TYPE_FACEBOOK:
            raise MarketingServiceError(
                f"Type de tâche non supporté : {tache_verrouillee.type_tache}"
            )

        auto_actif = bool(getattr(boutique, "auto_publier_fb", False))
        if not auto_actif and not (mode_manuel and forcer_publication):
            raise MarketingServiceError(
                "auto_publier_fb est désactivé sur la boutique."
            )

        post_id = _publier_sur_facebook(boutique, tache_verrouillee)

    except MarketingServiceError as exc:
        erreur_msg = str(exc)
        logger.warning("Échec tâche marketing #%s : %s", tache.pk, erreur_msg)
        TacheMarketing.objects.filter(pk=tache.pk).update(
            statut=STATUT_ECHEC,
            erreur_log=erreur_msg[:1000],
        )
        return False
    except Exception:
        logger.exception("Erreur imprévue, tâche #%s", tache.pk)
        TacheMarketing.objects.filter(pk=tache.pk).update(
            statut=STATUT_ECHEC,
            erreur_log="Erreur imprévue.",
        )
        return False

    log_ok = f"Publié sur Facebook (id={post_id})" if post_id else "Publié sur Facebook."
    TacheMarketing.objects.filter(pk=tache.pk).update(
        statut=STATUT_TERMINE,
        erreur_log=log_ok[:1000],
    )
    return True


def planifier_tache_auto(
    boutique: ProfilBoutique,
    *,
    titre: str,
    contenu: str,
    produit: Produit | None = None,
    type_tache: str = TYPE_FACEBOOK,
    delai_minutes: int = 0,
    date_prevue=None,
) -> TacheMarketing:
    maintenant = timezone.now()
    if date_prevue is not None:
        cible = date_prevue
    else:
        cible = maintenant + timedelta(minutes=max(0, delai_minutes))

    return TacheMarketing.objects.create(
        boutique=boutique,
        produit=produit,
        type_tache=type_tache,
        titre=(titre or "Publication automatique")[:200],
        contenu=(contenu or "").strip(),
        date_prevue=cible,
        statut=STATUT_PLANIFIE,
        erreur_log="",
    )


def planifier_publication_produit(
    produit: Produit,
    *,
    delai_minutes: int = 0,
) -> TacheMarketing:
    boutique = produit.boutique
    prix_formate = _formater_prix_fcfa(getattr(produit, "prix", None))
    prix_txt = f" — {prix_formate}" if prix_formate else ""
    titre = f"Nouveau : {produit.nom}{prix_txt}"
    specs = (getattr(produit, "caracteristiques", "") or "").strip()
    contenu = specs or f"Découvrez {produit.nom} chez {boutique.nom} !"

    return planifier_tache_auto(
        boutique=boutique,
        produit=produit,
        type_tache=TYPE_FACEBOOK,
        titre=titre,
        contenu=contenu,
        delai_minutes=delai_minutes,
    )


def executer_taches_dues(limite: int = 50) -> dict[str, int]:
    maintenant = timezone.now()
    taches = list(
        TacheMarketing.objects.select_related("boutique", "produit")
        .filter(
            statut=STATUT_PLANIFIE,
            date_prevue__lte=maintenant,
        )
        .order_by("date_prevue", "id")[:limite]
    )

    termine = 0
    echecs = 0

    for tache in taches:
        if _executer_une_tache(tache, mode_manuel=False, forcer_publication=False):
            termine += 1
        else:
            echecs += 1

    return {"termine": termine, "echecs": echecs}


def executer_tache_manuelle(
    tache_id: int,
    *,
    boutique: ProfilBoutique | None = None,
    forcer_publication: bool = False,
) -> dict[str, Any]:
    qs = TacheMarketing.objects.select_related("boutique", "produit")
    if boutique is not None:
        qs = qs.filter(boutique=boutique)

    tache = qs.filter(pk=tache_id).first()
    if tache is None:
        raise TacheMarketing.DoesNotExist(
            f"TacheMarketing #{tache_id} introuvable pour cette boutique."
        )

    if tache.statut == STATUT_TERMINE:
        return {
            "ok": True,
            "tache_id": tache.pk,
            "statut": tache.statut,
            "message": "Cette tâche est déjà publiée.",
        }

    ok = _executer_une_tache(
        tache,
        mode_manuel=True,
        forcer_publication=forcer_publication,
    )
    tache.refresh_from_db(fields=["statut", "erreur_log"])

    return {
        "ok": ok,
        "tache_id": tache.pk,
        "statut": tache.statut,
        "erreur_log": tache.erreur_log,
    }
