import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from django.conf import settings


class MetaClientError(Exception):
    """Erreur levée lors d'un appel à l'API Graph Meta."""


def get_shop_baby_info() -> dict:
    page_id = getattr(settings, "META_SHOP_BABY_PAGE_ID", "").strip()
    token = getattr(settings, "META_SHOP_BABY_PAGE_TOKEN", "").strip()
    version = getattr(settings, "FACEBOOK_GRAPH_VERSION", "v27.0").strip() or "v27.0"

    if not page_id or not token:
        raise MetaClientError("META_SHOP_BABY_PAGE_ID ou META_SHOP_BABY_PAGE_TOKEN est manquant.")

    query = urlencode({"fields": "id,name"})
    url = f"https://graph.facebook.com/{version}/{page_id}?{query}"
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )

    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            err_body = json.loads(exc.read().decode("utf-8"))
            message = err_body.get("error", {}).get("message", f"Erreur HTTP {exc.code}.")
        except Exception:
            message = f"Erreur HTTP {exc.code} lors de l'appel à Meta."
        raise MetaClientError(message) from None
    except URLError:
        raise MetaClientError("Impossible de joindre l'API Graph Meta.") from None
    except Exception:
        raise MetaClientError("Réponse invalide de l'API Graph Meta.") from None

    if "error" in payload:
        message = payload["error"].get("message", "Erreur Meta inconnue.")
        raise MetaClientError(message)

    return payload


def publish_shop_baby_post(message: str, link: str = "") -> dict:
    """Publie un message (et optionnellement un lien) sur la Page Shop Baby."""
    page_id = getattr(settings, "META_SHOP_BABY_PAGE_ID", "").strip()
    token = getattr(settings, "META_SHOP_BABY_PAGE_TOKEN", "").strip()
    version = getattr(settings, "FACEBOOK_GRAPH_VERSION", "v27.0").strip() or "v27.0"

    if not page_id or not token:
        raise MetaClientError("META_SHOP_BABY_PAGE_ID ou META_SHOP_BABY_PAGE_TOKEN est manquant.")

    texte = (message or "").strip()
    lien = (link or "").strip()
    if not texte and not lien:
        raise MetaClientError("Fournis au moins un message ou un lien à publier.")

    data = {}
    if texte:
        data["message"] = texte
    if lien:
        data["link"] = lien

    url = f"https://graph.facebook.com/{version}/{page_id}/feed"
    body = urlencode(data).encode("utf-8")
    request = Request(
        url,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {token}",
        },
    )

    try:
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            err_body = json.loads(exc.read().decode("utf-8"))
            err_msg = err_body.get("error", {}).get("message", f"Erreur HTTP {exc.code}.")
        except Exception:
            err_msg = f"Erreur HTTP {exc.code} lors de la publication Meta."
        raise MetaClientError(err_msg) from None
    except URLError:
        raise MetaClientError("Impossible de joindre l'API Graph Meta.") from None
    except Exception:
        raise MetaClientError("Réponse invalide de l'API Graph Meta.") from None

    if "error" in payload:
        err_msg = payload["error"].get("message", "Erreur Meta inconnue.")
        raise MetaClientError(err_msg)

    return payload
