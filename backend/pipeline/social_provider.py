import os
import re
from urllib.parse import urlsplit

from django.conf import settings
from rest_framework.exceptions import APIException


class ComposioUnavailable(APIException):
    status_code = 503
    default_detail = "Composio is unavailable. Check the project key and permissions, then try again."


REFERENCE = re.compile(r"[A-Za-z0-9_-]{1,160}")
LINKEDIN_MEMBER = re.compile(r"[A-Za-z0-9_-]{1,106}")


def create_client(key, **options):
    os.environ.setdefault("COMPOSIO_CACHE_DIR", str(settings.BASE_DIR.parent / "output" / "composio"))
    try:
        from composio import Composio

        return Composio(api_key=key, timeout=8, max_retries=0, allow_tracking=False, **options)
    except ImportError:
        raise ComposioUnavailable("Install backend/requirements-composio.txt to enable integrations.") from None
    except Exception:
        raise ComposioUnavailable() from None


def tiktok_config(provider, preferred):
    if preferred and not REFERENCE.fullmatch(preferred):
        return None
    try:
        page = provider.auth_configs.list(
            toolkit_slug="tiktok", show_disabled=False, is_composio_managed=False,
            **({"search": preferred} if preferred else {}), limit=100,
        )
        ids = [
            config.id for config in page.items
            if config.toolkit.slug == "tiktok" and config.status == "ENABLED"
            and config.type == "custom" and (not preferred or config.id == preferred)
        ]
        return ids[0] if len(ids) == 1 and not page.next_cursor else None
    except Exception:
        raise ComposioUnavailable() from None


def start_authorization(provider, user_id, platform, auth_config):
    try:
        options = {"auth_configs": {platform: auth_config}} if auth_config else {}
        session = provider.create(user_id=user_id, toolkits=[platform], manage_connections=False, **options)
        link = session.authorize(platform)
        url = urlsplit(link.redirect_url)
        if (url.scheme != "https" or url.netloc != "connect.composio.dev"
                or not url.path.startswith("/link/") or not REFERENCE.fullmatch(link.id)):
            raise ValueError("Unexpected Connect Link")
        return link
    except Exception:
        raise ComposioUnavailable("Composio could not start authorization for this platform.") from None


def connection_details(provider, user_id, platform, account_ref, auth_config=""):
    try:
        account = provider.connected_accounts.get(account_ref)
        config = account.auth_config.id
        # The reference comes from a link created server-side for this workspace. Some
        # SDK/API versions omit user_id, but a returned owner must match.
        if (account.id != account_ref or account.toolkit.slug != platform
                or getattr(account, "user_id", None) not in (None, "", user_id)
                or not REFERENCE.fullmatch(config) or (auth_config and config != auth_config)
                or getattr(account, "is_disabled", False)):
            return "disconnected", None
        return account.status.lower(), config
    except Exception as exc:
        if getattr(exc, "status_code", None) == 404:
            return "disconnected", None
        raise ComposioUnavailable() from None


def read_profile(provider, platform, account_ref):
    endpoints = {
        "linkedin": ("https://api.linkedin.com/v2/userinfo", None),
        "instagram": ("https://graph.instagram.com/me", "id,username"),
        "tiktok": ("https://open.tiktokapis.com/v2/user/info/", "open_id,display_name"),
    }
    endpoint, fields = endpoints[platform]
    try:
        parameters = [{"type": "query", "name": "fields", "value": fields}] if fields else None
        result = provider.tools.proxy(
            endpoint=endpoint, method="GET", connected_account_id=account_ref, parameters=parameters,
        )
        if result.status != 200 or not isinstance(result.data, dict):
            raise ValueError("Profile response unsuccessful")
        data = result.data
        if platform == "linkedin":
            profile_id, name = data["sub"], data["name"]
            if not LINKEDIN_MEMBER.fullmatch(profile_id):
                raise ValueError("Invalid LinkedIn member")
        elif platform == "instagram":
            profile_id, name = data["id"], data["username"]
        else:
            if data["error"]["code"] != "ok":
                raise ValueError("TikTok profile unavailable")
            user = data["data"]["user"]
            profile_id, name = user["open_id"], user["display_name"]
        if not isinstance(profile_id, str) or not REFERENCE.fullmatch(profile_id) or not isinstance(name, str) or not name.strip():
            raise ValueError("Incomplete profile")
        return profile_id, name.strip()[:200]
    except Exception:
        raise ComposioUnavailable("Composio could not verify the social profile. Check its permissions and try again.") from None
