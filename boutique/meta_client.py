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
