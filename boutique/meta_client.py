import logging
from typing import Any

import requests
from django.conf import settings

from .crypto_fb import TokenEncryptionError, dechiffrer_token_fb
from .models import ProfilBoutique

logger = logging.getLogger(__name__)

GRAPH_API_VERSION = (
    getattr(settings, "FACEBOOK_GRAPH_VERSION", "v27.0") or "v27.0"
).strip() or "v27.0"
META_TIMEOUT_SECONDS = 15


class MetaClientError(Exception):
    """Erreur lors d'un appel à l'API Graph Meta."""


def publier_message_page(page_id: str, page_token: str, message: str) -> str:
    page_id_clean = (page_id or "").strip()
    token_clean = (page_token or "").strip()
    message_clean = (message or "").strip()

    if not page_id_clean or not token_clean:
        raise MetaClientError("Page Facebook ou jeton d'accès manquant.")
    if not message_clean:
        raise MetaClientError("Le message de publication est vide.")

    url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{page_id_clean}/feed"
    payload: dict[str, Any] = {
        "message": message_clean,
        "access_token": token_clean,
    }

    try:
        resp = requests.post(url, data=payload, timeout=META_TIMEOUT_SECONDS)
        data = resp.json() if resp.content else {}
    except requests.RequestException as exc:
        raise MetaClientError(f"Erreur réseau Meta : {exc}") from exc
    except ValueError as exc:
        raise MetaClientError("Réponse Meta invalide (JSON).") from exc

    if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        err = data.get("error", {}) if isinstance(data, dict) else {}
        msg = err.get("message") or f"HTTP {resp.status_code}"
        raise MetaClientError(f"Échec Graph API Meta : {msg}")

    return str(data.get("id") or "")


def get_shop_baby_info() -> dict[str, Any]:
    page_id = (
        getattr(settings, "SHOP_BABY_PAGE_ID", "101022542717825") or "101022542717825"
    ).strip()

    try:
        boutique_id = int(getattr(settings, "SHOP_BABY_BOUTIQUE_ID", 0) or 0)
    except (TypeError, ValueError):
        boutique_id = 0

    boutique = (
        ProfilBoutique.objects.filter(pk=boutique_id).first()
        if boutique_id > 0
        else None
    )
    token_stocke = (
        (getattr(boutique, "facebook_page_token", "") or "").strip()
        if boutique
        else ""
    )

    token_ok = False
    token_error = ""
    if token_stocke:
        try:
            token_ok = bool(dechiffrer_token_fb(token_stocke))
        except TokenEncryptionError as exc:
            token_error = str(exc)

    return {
        "page_id": page_id,
        "graph_version": GRAPH_API_VERSION,
        "boutique_id": boutique_id,
        "boutique_nom": getattr(boutique, "nom", "") if boutique else "",
        "has_token": bool(token_stocke),
        "token_valid": token_ok,
        "token_error": token_error,
    }


def publish_shop_baby_post(message: str, page_token_override: str | None = None) -> str:
    page_id = (
        getattr(settings, "SHOP_BABY_PAGE_ID", "101022542717825") or "101022542717825"
    ).strip()

    token = (page_token_override or "").strip()
    if not token:
        try:
            boutique_id = int(getattr(settings, "SHOP_BABY_BOUTIQUE_ID", 0) or 0)
        except (TypeError, ValueError):
            boutique_id = 0

        boutique = (
            ProfilBoutique.objects.filter(pk=boutique_id).first()
            if boutique_id > 0
            else None
        )
        token_stocke = (
            (getattr(boutique, "facebook_page_token", "") or "").strip()
            if boutique
            else ""
        )
        if not token_stocke:
            raise MetaClientError(
                "Aucun jeton Shop Baby disponible (ni override ni profil boutique)."
            )
        try:
            token = dechiffrer_token_fb(token_stocke)
        except TokenEncryptionError as exc:
            raise MetaClientError(str(exc)) from exc

    return publier_message_page(page_id, token, message)
