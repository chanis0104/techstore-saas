import base64
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import io
import logging
import re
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
FACEBOOK_TIMEOUT_SECONDS = 25

TYPE_FACEBOOK = "FACEBOOK"
STATUT_EN_ATTENTE_VALIDATION = "EN_ATTENTE_VALIDATION"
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


def _nettoyer_lignes(texte: str) -> list[str]:
    lignes: list[str] = []
    for ligne in (texte or "").splitlines():
        net = re.sub(r"^\s*>\s*", "", ligne).strip()
        net = re.sub(r"\s{2,}", " ", net)
        if net:
            lignes.append(net)
    return lignes


def _lien_direct_boutique(boutique: ProfilBoutique) -> str:
    slug = (getattr(boutique, "slug", "") or "").strip()
    if not slug:
        return "https://techstore.casa/"
    return f"https://techstore.casa/b/{slug}/"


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


def _extraire_image_produit(produit: Produit | None) -> tuple[bytes, str, str] | None:
    if produit is None:
        return None
    raw = (getattr(produit, "image_base64", "") or "").strip()
    if not raw:
        return None

    mime = "image/jpeg"
    ext = "jpg"
    payload = raw

    if raw.startswith("data:"):
        header, _, b64_part = raw.partition(",")
        if not b64_part:
            return None
        payload = b64_part.strip()
        match = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64", header)
        if match:
            mime = match.group(1).lower()
            if "png" in mime:
                ext = "png"
            elif "webp" in mime:
                ext = "webp"
            elif "gif" in mime:
                ext = "gif"

    try:
        data = base64.b64decode(payload, validate=False)
    except Exception:
        logger.warning("image_base64 invalide pour le produit #%s", produit.pk)
        return None

    if not data or len(data) < 32:
        return None

    return data, f"produit_{produit.pk}.{ext}", mime


def _copy_fallback(
    boutique: ProfilBoutique,
    produit: Produit | None,
    titre_libre: str,
    contenu_libre: str,
) -> str:
    lien = _lien_direct_boutique(boutique)
    if produit is not None:
        nom = (produit.nom or "").strip()
        prix = _formater_prix_fcfa(produit.prix)
        specs = _nettoyer_lignes(produit.caracteristiques or "")[:3]
        accroche = f"✨ {nom} — {prix}" if prix else f"✨ {nom}"
        puces = (
            "\n".join(f"• {s}" for s in specs)
            if specs
            else f"• Disponible chez {boutique.nom}"
        )
        return f"{accroche}\n\n{puces}\n\n👉 Commander ici : {lien}".strip()

    lignes = _nettoyer_lignes(contenu_libre or titre_libre)
    corps = (
        "\n".join(f"• {l}" for l in lignes[:4])
        if lignes
        else (titre_libre or boutique.nom)
    )
    return f"✨ {boutique.nom}\n\n{corps}\n\n👉 Découvrir la boutique : {lien}".strip()


def generer_copy_marketing_ia(
    boutique: ProfilBoutique,
    *,
    produit: Produit | None = None,
    titre_libre: str = "",
    contenu_libre: str = "",
) -> str:
    """Réutilise appeler_gemini du module views (sans toucher au chat catalogue)."""
    fallback = _copy_fallback(boutique, produit, titre_libre, contenu_libre)
    api_key = (getattr(settings, "GEMINI_API_KEY", "") or "").strip()
    if not api_key:
        return fallback

    try:
        from .views import appeler_gemini
    except Exception:
        return fallback

    lien = _lien_direct_boutique(boutique)
    style_canevas = (getattr(boutique, "canevas_fb_style", "") or "").strip()
    if produit is not None:
        prix = _formater_prix_fcfa(produit.prix)
        brief = (
            f"Boutique: {boutique.nom} (Secteur: {boutique.get_secteur_display()})\n"
            f"Produit: {produit.nom}\n"
            f"Prix: {prix}\n"
            f"Caractéristiques: {produit.caracteristiques}\n"
            f"Lien direct boutique: {lien}"
        )
    else:
        brief = (
            f"Boutique: {boutique.nom} (Secteur: {boutique.get_secteur_display()})\n"
            f"Titre: {titre_libre}\n"
            f"Message: {contenu_libre}\n"
            f"Lien direct boutique: {lien}"
        )

    if style_canevas:
        brief += f"\nStyle canevas approuvé à respecter: {style_canevas}"

    instruction = (
        "Tu es un copywriter Facebook orienté conversion pour une boutique en ligne.\n"
        "RÈGLES STRICTES:\n"
        "- Jamais de '>' en début de ligne.\n"
        "- 1 accroche courte avec emoji, 2 à 3 puces '•', 1 appel à l'action clair.\n"
        "- Inclure EXACTEMENT ce lien une seule fois : " + lien + "\n"
        "- Pas de hashtags excessifs, pas de blabla."
    )

    ok, texte = appeler_gemini(instruction, brief, api_key)
    if not ok or not texte:
        return fallback

    lignes = _nettoyer_lignes(texte)
    resultat = "\n".join(lignes).strip()
    if lien not in resultat:
        resultat = f"{resultat}\n\n👉 {lien}".strip()
    return resultat or fallback


def construire_apercu_facebook(tache: TacheMarketing) -> dict[str, Any]:
    boutique = tache.boutique
    produit = tache.produit
    lien = _lien_direct_boutique(boutique)
    message = _construire_message_tache(tache)

    image_src = ""
    if produit is not None:
        raw = (getattr(produit, "image_base64", "") or "").strip()
        if raw:
            image_src = (
                raw if raw.startswith("data:") else f"data:image/jpeg;base64,{raw}"
            )

    prix_formate = (
        _formater_prix_fcfa(getattr(produit, "prix", None)) if produit else ""
    )
    return {
        "page_nom": getattr(boutique, "facebook_page_name", "") or boutique.nom,
        "produit_nom": getattr(produit, "nom", "") if produit else tache.titre,
        "prix_formate": prix_formate,
        "message": message,
        "image_src": image_src,
        "has_image": bool(image_src),
        "lien_boutique": lien,
        "canevas_approuve": bool(getattr(boutique, "canevas_fb_approuve", False)),
    }


def _construire_message_tache(tache: TacheMarketing) -> str:
    boutique = tache.boutique
    lien = _lien_direct_boutique(boutique)
    lignes = _nettoyer_lignes(tache.contenu or tache.titre or "")
    message = "\n".join(lignes).strip()
    if lien not in message:
        message = f"{message}\n\n👉 {lien}".strip()
    return message


def _publier_sur_facebook(boutique: ProfilBoutique, tache: TacheMarketing) -> str:
    page_id, page_token = _valider_config_facebook(boutique)
    message = _construire_message_tache(tache)
    if not message:
        raise MarketingServiceError("Le contenu de la publication est vide.")

    image_tuple = _extraire_image_produit(tache.produit)

    try:
        if image_tuple is not None:
            image_bytes, filename, mime = image_tuple
            endpoint = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{page_id}/photos"
            response = requests.post(
                endpoint,
                data={
                    "caption": message,
                    "access_token": page_token,
                },
                files={
                    "source": (filename, io.BytesIO(image_bytes), mime),
                },
                timeout=FACEBOOK_TIMEOUT_SECONDS,
            )
        else:
            endpoint = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{page_id}/feed"
            response = requests.post(
                endpoint,
                data={
                    "message": message,
                    "access_token": page_token,
                },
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

    return str(data.get("post_id") or data.get("id") or "")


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
    statut_initial: str | None = None,
) -> TacheMarketing:
    maintenant = timezone.now()
    cible = (
        date_prevue
        if date_prevue is not None
        else maintenant + timedelta(minutes=max(0, delai_minutes))
    )
    copy_ia = generer_copy_marketing_ia(
        boutique,
        produit=produit,
        titre_libre=titre,
        contenu_libre=contenu,
    )
    if statut_initial is not None:
        statut = statut_initial
    else:
        canevas_ok = bool(getattr(boutique, "canevas_fb_approuve", False))
        statut = STATUT_PLANIFIE if canevas_ok else STATUT_EN_ATTENTE_VALIDATION

    return TacheMarketing.objects.create(
        boutique=boutique,
        produit=produit,
        type_tache=type_tache,
        titre=(titre or "Publication automatique")[:200],
        contenu=copy_ia,
        date_prevue=cible,
        statut=statut,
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
    titre = f"{produit.nom}{prix_txt}"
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


def approuver_canevas_et_planifier(
    boutique: ProfilBoutique,
    tache: TacheMarketing,
    *,
    contenu_valide: str = "",
    style_canevas: str = "",
) -> TacheMarketing:
    if contenu_valide.strip():
        tache.contenu = _construire_message_tache(
            TacheMarketing(
                boutique=boutique,
                produit=tache.produit,
                titre=tache.titre,
                contenu=contenu_valide.strip(),
            )
        )
    boutique.canevas_fb_approuve = True
    if style_canevas.strip():
        boutique.canevas_fb_style = style_canevas.strip()[:500]
    boutique.save(update_fields=["canevas_fb_approuve", "canevas_fb_style"])

    tache.statut = STATUT_PLANIFIE
    tache.date_prevue = timezone.now()
    tache.save(update_fields=["contenu", "statut", "date_prevue"])
    return tache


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
