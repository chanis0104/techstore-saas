import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

PREFIX_V1 = "enc:v1:"
_PBKDF2_SALT = b"techstore.casa.fb-token.v1"
_PBKDF2_ITERATIONS = 100_000


class TokenEncryptionError(Exception):
    """Erreur de configuration ou de dÃ©chiffrement du jeton Facebook."""


def _is_debug() -> bool:
    return bool(getattr(settings, "DEBUG", False))


def _get_fernet() -> Fernet:
    raw_key = (getattr(settings, "FACEBOOK_TOKEN_ENCRYPTION_KEY", "") or "").strip()
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except Exception as exc:
            raise TokenEncryptionError(
                "FACEBOOK_TOKEN_ENCRYPTION_KEY est invalide (clÃ© Fernet base64 attendue)."
            ) from exc

    if _is_debug():
        secret = (getattr(settings, "SECRET_KEY", "") or "").encode("utf-8")
        if not secret:
            raise TokenEncryptionError("SECRET_KEY manquante pour dÃ©river la clÃ© Fernet.")
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            secret,
            _PBKDF2_SALT,
            iterations=_PBKDF2_ITERATIONS,
            dklen=32,
        )
        fernet_key = base64.urlsafe_b64encode(derived)
        return Fernet(fernet_key)

    raise TokenEncryptionError(
        "FACEBOOK_TOKEN_ENCRYPTION_KEY doit Ãªtre dÃ©finie en production."
    )


def chiffrer_token_fb(token_clair: str) -> str:
    valeur = (token_clair or "").strip()
    if not valeur:
        return ""
    if valeur.startswith(PREFIX_V1):
        return valeur
    fernet = _get_fernet()
    chiffre = fernet.encrypt(valeur.encode("utf-8")).decode("utf-8")
    return f"{PREFIX_V1}{chiffre}"


def dechiffrer_token_fb(
    valeur_stockee: str,
    *,
    allow_legacy_plain: Optional[bool] = None,
) -> str:
    valeur = (valeur_stockee or "").strip()
    if not valeur:
        return ""

    if valeur.startswith(PREFIX_V1):
        fernet = _get_fernet()
        payload = valeur[len(PREFIX_V1):].encode("utf-8")
        try:
            return fernet.decrypt(payload).decode("utf-8").strip()
        except InvalidToken as exc:
            raise TokenEncryptionError(
                "Impossible de dÃ©chiffrer le jeton Facebook (clÃ© incorrecte ou donnÃ©e altÃ©rÃ©e)."
            ) from exc

    allow_plain = _is_debug() if allow_legacy_plain is None else bool(allow_legacy_plain)
    if allow_plain:
        return valeur

    raise TokenEncryptionError("Jeton Facebook non chiffrÃ© refusÃ© hors mode DEBUG.")


def est_token_fb_chiffre(valeur_stockee: str) -> bool:
    return (valeur_stockee or "").strip().startswith(PREFIX_V1)