"""Explicit development defaults; production fails closed without its secrets."""
import json
import ipaddress
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

import dj_database_url
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
ENVIRONMENT = os.environ.get("DJANGO_ENV", "development")
if ENVIRONMENT not in {"development", "production", "test"}:
    raise ImproperlyConfigured("DJANGO_ENV must be development, test, or production.")
DEBUG = ENVIRONMENT == "development"
PRODUCTION = ENVIRONMENT == "production"


def flag(name, default=False):
    value = os.environ.get(name, str(default)).lower()
    if value not in {"true", "false", "1", "0"}:
        raise ImproperlyConfigured(f"{name} must be true or false.")
    return value in {"true", "1"}


def csv_env(name, default=""):
    return [value.strip() for value in os.environ.get(name, default).split(",") if value.strip()]


LOCAL_DIR = BASE_DIR / ".local"
if not PRODUCTION:
    LOCAL_DIR.mkdir(mode=0o700, exist_ok=True)
    secret_file = LOCAL_DIR / "development-secrets.json"
    if not secret_file.exists():
        # Unique development keys, persisted across restarts; never production keys.
        try:
            with open(secret_file, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
                json.dump({"secret_key": secrets.token_urlsafe(64), "encryption_key": Fernet.generate_key().decode()}, handle)
        except FileExistsError:
            pass
    local_secrets = json.loads(secret_file.read_text())
else:
    local_secrets = {}

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", local_secrets.get("secret_key", ""))
ENQUIRY_ENCRYPTION_KEYS = csv_env("ENQUIRY_ENCRYPTION_KEYS", local_secrets.get("encryption_key", ""))
if len(SECRET_KEY) < 50 or not ENQUIRY_ENCRYPTION_KEYS:
    raise ImproperlyConfigured("Set a strong DJANGO_SECRET_KEY and independent ENQUIRY_ENCRYPTION_KEYS.")
for encryption_key in ENQUIRY_ENCRYPTION_KEYS:
    try:
        Fernet(encryption_key.encode("ascii"))
    except (ValueError, UnicodeError) as exc:
        raise ImproperlyConfigured("Each enquiry encryption key must be a valid Fernet key.") from exc

SITE_URL = os.environ.get("SITE_URL", "http://127.0.0.1:8000").rstrip("/")
ALLOWED_HOSTS = csv_env("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]" if not PRODUCTION else "")
CSRF_TRUSTED_ORIGINS = csv_env("DJANGO_CSRF_TRUSTED_ORIGINS")
SITE_APPROVED = flag("SITE_APPROVED")
INTAKE_ENABLED = flag("INTAKE_ENABLED", not PRODUCTION)
if PRODUCTION:
    parsed_url = urlsplit(SITE_URL)
    if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured("Production requires explicit DJANGO_ALLOWED_HOSTS.")
    if parsed_url.scheme != "https" or not parsed_url.hostname or parsed_url.path or parsed_url.query or parsed_url.fragment:
        raise ImproperlyConfigured("Set SITE_URL to the canonical HTTPS origin.")
    if parsed_url.hostname not in ALLOWED_HOSTS:
        raise ImproperlyConfigured("The SITE_URL hostname must be in DJANGO_ALLOWED_HOSTS.")

INSTALLED_APPS = [
    "firm.apps.FirmAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "firm.apps.FirmConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "firm.middleware.PrivacySecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "firm.middleware.StaffSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "firm.context_processors.site_context",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
database_url = os.environ.get("DATABASE_URL")
if PRODUCTION and not database_url:
    raise ImproperlyConfigured("Production requires a PostgreSQL DATABASE_URL.")
DATABASES = {"default": dj_database_url.parse(database_url, conn_max_age=60) if database_url else {
    "ENGINE": "django.db.backends.sqlite3", "NAME": LOCAL_DIR / "db.sqlite3", "OPTIONS": {"timeout": 20},
}}
if PRODUCTION and DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Use PostgreSQL in production for shared, atomic throttling.")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 14}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher", "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher"]
LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Maseru"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
WHITENOISE_MANIFEST_STRICT = True
WHITENOISE_MAX_AGE = 31536000

SECURE_SSL_REDIRECT = PRODUCTION
SECURE_HSTS_SECONDS = 31536000 if PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = PRODUCTION
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "no-referrer"
X_FRAME_OPTIONS = "DENY"
# Enable only behind a proxy that STRIPS incoming X-Forwarded-Proto and sets it itself.
if flag("TRUST_PROXY_HTTPS"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False
try:
    TRUSTED_PROXY_NETWORKS = [ipaddress.ip_network(value, strict=True) for value in csv_env("TRUSTED_PROXY_CIDRS")]
except ValueError as exc:
    raise ImproperlyConfigured("TRUSTED_PROXY_CIDRS must contain valid, explicit network ranges.") from exc
CSRF_COOKIE_SECURE = PRODUCTION
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "firm.views.csrf_failure"
SESSION_COOKIE_SECURE = PRODUCTION
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_AGE = 1800
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_SAVE_EVERY_REQUEST = False
OTP_TOTP_ISSUER = "M.J. Thienyane & Associates"
STAFF_CHALLENGE_SECONDS = 300
STAFF_IDLE_TIMEOUT = 900
STAFF_ABSOLUTE_TIMEOUT = 28800
DATA_UPLOAD_MAX_MEMORY_SIZE = 131072
PUBLIC_REQUEST_BODY_LIMIT = 16384
DATA_UPLOAD_MAX_NUMBER_FIELDS = 30
DATA_UPLOAD_MAX_NUMBER_FILES = 4
IMAGE_REQUEST_BODY_LIMIT = 11 * 1024 * 1024
SITE_SETTINGS_BODY_LIMIT = 21 * 1024 * 1024  # Logo, favicon, hero and About photo in one edit.
FILE_UPLOAD_MAX_MEMORY_SIZE = 0
FORM_MIN_SECONDS = 3
FORM_MAX_AGE = 7200
ENQUIRY_RETENTION_DAYS = 90
SECURITY_RETENTION_DAYS = 30
AUDIT_RETENTION_DAYS = 365
ENQUIRY_NOTIFICATION_EMAIL = os.environ.get("ENQUIRY_NOTIFICATION_EMAIL", "")
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.dummy.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = flag("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "website@localhost")

# No request bodies, query strings, client addresses, or user-agent strings in app logs.
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["privacy"]}},
    "filters": {"privacy": {"()": "firm.logging.SafeLogFilter"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {"django.server": {"handlers": ["console"], "level": "ERROR", "propagate": False}},
}
