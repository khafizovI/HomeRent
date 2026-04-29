from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = "replace-this-with-a-secure-secret-key"
DEBUG = True


def _csv_env(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def _merge_unique(*groups: list[str]) -> list[str]:
    merged: list[str] = []
    for group in groups:
        for item in group:
            if item not in merged:
                merged.append(item)
    return merged


def _origins_for_hosts(hosts: list[str], port: str) -> list[str]:
    origins: list[str] = []
    for host in hosts:
        if "://" in host:
            normalized = host.rstrip("/")
            origins.append(normalized)
            continue
        for scheme in ("http", "https"):
            origins.append(f"{scheme}://{host}")
            if port:
                origins.append(f"{scheme}://{host}:{port}")
    return origins


APP_PORT = (os.getenv("APP_PORT", "8000") or "").strip()
LOCAL_HOSTS = ["127.0.0.1", "localhost"]
TAILSCALE_HOSTS = _csv_env("TAILSCALE_HOSTS", "none.tail5903af.ts.net")
TAILSCALE_IPS = _csv_env("TAILSCALE_IPS", "100.81.252.29")

ALLOWED_HOSTS = _merge_unique(
    LOCAL_HOSTS,
    TAILSCALE_HOSTS,
    TAILSCALE_IPS,
    _csv_env("ALLOWED_HOSTS"),
)
CSRF_TRUSTED_ORIGINS = _merge_unique(
    _origins_for_hosts(LOCAL_HOSTS + TAILSCALE_HOSTS + TAILSCALE_IPS, APP_PORT),
    _csv_env("CSRF_TRUSTED_ORIGINS"),
)

INSTALLED_APPS = [
    "jazzmin",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "rentals",
    "telegram_bot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "homerentuz.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "rentals.context_processors.common",
            ],
        },
    },
]

WSGI_APPLICATION = "homerentuz.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "homerent"),
        "USER": os.getenv("POSTGRES_USER", "postgres"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "postgres"),
        "HOST": os.getenv("POSTGRES_HOST", "localhost"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SITE_ID = 1
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"
ACCOUNT_LOGOUT_ON_GET = True
ACCOUNT_EMAIL_REQUIRED = True
ACCOUNT_USERNAME_REQUIRED = False
ACCOUNT_AUTHENTICATION_METHOD = "email"
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_SESSION_REMEMBER = True
ACCOUNT_SIGNUP_FORM_CLASS = "rentals.forms.NamedSignupForm"

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "false").lower() == "true"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "false").lower() == "true"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@homerentuz.local")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_BOT_USERNAME = os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
TELEGRAM_AUTH_CODE_TTL = int(os.getenv("TELEGRAM_AUTH_CODE_TTL", "300"))
TELEGRAM_AUTH_SESSION_TTL = int(os.getenv("TELEGRAM_AUTH_SESSION_TTL", "1800"))

CACHES = {
    "default": {
        "BACKEND": os.getenv(
            "CACHE_BACKEND",
            "django.core.cache.backends.locmem.LocMemCache",
        ),
        "LOCATION": os.getenv("CACHE_LOCATION", "homerent-cache"),
        "TIMEOUT": int(os.getenv("CACHE_TIMEOUT", "120")),
    }
}

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"prompt": "select_account"},
        "APP": {
            "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
            "secret": os.getenv("GOOGLE_CLIENT_SECRET", ""),
            "key": "",
        },
    }
}

# Admin UI theming
JAZZMIN_SETTINGS = {
    "site_title": "HomeRent Admin",
    "site_header": "HomeRent Administration",
    "welcome_sign": "Welcome to HomeRent Admin",
    "hide_models": [
        "account.emailaddress",
        "auth.group",
        "rentals.profile",
        "rentals.supportmessage",
        "rentals.usercomment",
        "rentals.wish",
        "sites.site",
        "socialaccount.socialaccount",
        "socialaccount.socialapp",
        "socialaccount.socialtoken",
    ],
    "order_with_respect_to": [
        "rentals.rentallisting",
        "rentals.ownerverificationdocument",
        "rentals.complaintreport",
        "rentals.supportthread",
        "rentals.viewingrequest",
        "rentals.conversation",
        "rentals.message",
        "rentals.moderationauditlog",
        "auth.user",
    ],
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(levelname)s %(asctime)s %(name)s %(message)s",
        },
        "simple": {
            "format": "%(levelname)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        "app_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "homerent.log"),
            "maxBytes": 1024 * 1024 * 2,
            "backupCount": 3,
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django.request": {
            "handlers": ["console", "app_file"],
            "level": os.getenv("DJANGO_REQUEST_LOG_LEVEL", "ERROR"),
            "propagate": False,
        },
        "rentals": {
            "handlers": ["console", "app_file"],
            "level": os.getenv("RENTALS_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}

SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
if SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.django import DjangoIntegration

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            integrations=[DjangoIntegration()],
            traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.0")),
            send_default_pii=True,
            environment=os.getenv("SENTRY_ENVIRONMENT", "development" if DEBUG else "production"),
        )
    except ImportError:
        pass
