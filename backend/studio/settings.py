import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEMO_MODE = os.environ.get("SOCIAL_STUDIO_DEMO") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or ("development-only-key" if DEMO_MODE else "")
DEBUG = DEMO_MODE
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
if not DEMO_MODE:
    ALLOWED_HOSTS += [
        host.strip()
        for host in os.environ.get("SOCIAL_STUDIO_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    ]
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
ROOT_URLCONF = "studio.urls"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/api/account/"
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("SOCIAL_STUDIO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "pipeline",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.contrib.auth.context_processors.auth"]},
}]
MIDDLEWARE = [
    "pipeline.middleware.LocalDevelopmentCors",
    "django.middleware.security.SecurityMiddleware",
    "pipeline.middleware.RequestBodyLimit",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SOCIAL_STUDIO_DB", BASE_DIR / "local.sqlite3"),
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
    }
}
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "pipeline.authentication.LocalDemoAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
DEVELOPMENT_ORIGINS = {"http://localhost:3000", "http://127.0.0.1:3000"}
if DEMO_MODE:
    CSRF_TRUSTED_ORIGINS += sorted(DEVELOPMENT_ORIGINS)
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024
API_MAX_STRUCTURED_BODY_BYTES = 256 * 1024
PAPER_MAX_UPLOAD_BYTES = 8 * 1024 * 1024
PAPER_MULTIPART_OVERHEAD_BYTES = 64 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
FILE_UPLOAD_HANDLERS = [
    "pipeline.uploads.PaperUploadBudget",
    "django.core.files.uploadhandler.MemoryFileUploadHandler",
    "django.core.files.uploadhandler.TemporaryFileUploadHandler",
]
USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Local render switches from env/local.env (demo only; other keys in that file are never loaded here).
# Skipped under `manage.py test` so the suite never launches a browser because of a developer's local file.
LOCAL_RENDER_KEYS = {"SOCIAL_STUDIO_RENDER_PNG", "SOCIAL_STUDIO_CHROMIUM_CHANNEL", "SOCIAL_STUDIO_BACKGROUND_RENDER"}
if DEMO_MODE and sys.argv[1:2] != ["test"]:
    try:
        for line in (BASE_DIR.parent / "env" / "local.env").read_text().splitlines():
            name, separator, value = line.removeprefix("export ").partition("=")
            if separator and name.strip() in LOCAL_RENDER_KEYS:
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))
    except (OSError, UnicodeError):
        pass
RENDER_PNG = DEMO_MODE and os.environ.get("SOCIAL_STUDIO_RENDER_PNG") == "1"
# The test suite never inherits a developer's live publishing switch; tests opt in explicitly.
if sys.argv[1:2] == ["test"]:
    os.environ["SOCIAL_STUDIO_LIVE_PUBLISH"] = "0"
BACKGROUND_RENDER = RENDER_PNG and os.environ.get("SOCIAL_STUDIO_BACKGROUND_RENDER") == "1"
