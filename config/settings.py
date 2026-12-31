import os
from pathlib import Path
import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

# 1. ClÃ© secrÃ¨te : obligatoire en production ; repli local uniquement si DEBUG=True
DEBUG = os.environ.get("DEBUG", "False") == "True"

SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-secret-key"
    else:
        raise RuntimeError("SECRET_KEY doit Ãªtre dÃ©finie dans l'environnement.")

# 2. HÃ´tes autorisÃ©s
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "ALLOWED_HOSTS",
        "techstore.casa,www.techstore.casa,.onrender.com,127.0.0.1,localhost",
    ).split(",")
    if host.strip()
]

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CSRF_TRUSTED_ORIGINS",
        "https://techstore.casa,https://www.techstore.casa,https://*.onrender.com",
    ).split(",")
    if origin.strip()
]

# Proxy HTTPS (Render) & cookies sÃ©curisÃ©s
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "boutique",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Base de donnÃ©es : PostgreSQL via DATABASE_URL sur Render, SQLite en secours local
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Africa/Douala"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# E-mails : SMTP si EMAIL_HOST est dÃ©fini, console sinon
EMAIL_TIMEOUT = 10
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True") == "True"
    EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "False") == "True"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@techstore.casa")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Configuration Meta / Facebook (OAuth 1 clic + chiffrement des jetons)
FACEBOOK_APP_ID = os.environ.get("FACEBOOK_APP_ID", "").strip()
FACEBOOK_APP_SECRET = os.environ.get("FACEBOOK_APP_SECRET", "").strip()
FACEBOOK_GRAPH_VERSION = os.environ.get("FACEBOOK_GRAPH_VERSION", "v27.0").strip() or "v27.0"
FACEBOOK_TOKEN_ENCRYPTION_KEY = os.environ.get("FACEBOOK_TOKEN_ENCRYPTION_KEY", "").strip()
META_SHOP_BABY_PAGE_ID = os.environ.get("META_SHOP_BABY_PAGE_ID", "101022542717825").strip()
META_SHOP_BABY_PAGE_TOKEN = os.environ.get("META_SHOP_BABY_PAGE_TOKEN", "").strip()
#print(
 #   "[CHECK META]",
  #  "PAGE_ID:", META_SHOP_BABY_PAGE_ID,
   # "| TOKEN_LOADED:", bool(META_SHOP_BABY_PAGE_TOKEN),
    #"| LEN:", len(META_SHOP_BABY_PAGE_TOKEN),
#)

try:
    SHOP_BABY_BOUTIQUE_ID = int(os.environ.get("SHOP_BABY_BOUTIQUE_ID") or 0)
except (TypeError, ValueError):
    SHOP_BABY_BOUTIQUE_ID = 0

SHOP_BABY_PAGE_ID = (
    os.environ.get("SHOP_BABY_PAGE_ID") or "101022542717825"
).strip()

FACEBOOK_GRAPH_VERSION = (
    os.environ.get("FACEBOOK_GRAPH_VERSION") or "v27.0"
).strip()

