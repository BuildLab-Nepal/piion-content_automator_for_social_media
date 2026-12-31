import os
from pathlib import Path

from django.conf import settings
from django.utils.crypto import salted_hmac


def configuration_values(*names, defaults=None):
    local = {}
    if settings.DEMO_MODE:
        try:
            for line in (settings.BASE_DIR.parent / "env" / "local.env").read_text().splitlines():
                name, separator, value = line.partition("=")
                if separator and name.strip() in names:
                    local[name.strip()] = value.strip().strip("\"'")
        except (OSError, UnicodeError):
            pass
    fallback = defaults or {}
    return {name: os.environ.get(name, local.get(name, fallback.get(name, ""))).strip() for name in names}


def workspace_user(workspace, namespace=None):
    """Composio user ID that owns this workspace's connected accounts."""
    if namespace is None:
        namespace = configuration_values("SOCIAL_STUDIO_COMPOSIO_NAMESPACE")["SOCIAL_STUDIO_COMPOSIO_NAMESPACE"]
    # Distinguish databases used with the same project key, including copied demo databases.
    namespace = namespace or str(Path(settings.DATABASES["default"]["NAME"]).resolve())
    digest = salted_hmac("social-studio.composio", f"{namespace}:{workspace.pk}", algorithm="sha256")
    return f"social-studio-{digest.hexdigest()}"
