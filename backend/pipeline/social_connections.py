from urllib.parse import urlsplit

from django.http import Http404
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import OWNER_ROLES, workspace_for
from .composio_config import configuration_values, workspace_user
from .live_api import client
from .views import Conflict


TOOLKITS = frozenset({"facebook", "instagram", "reddit", "threads", "tiktok", "twitter"})


class ConnectionUnavailable(APIException):
    status_code = 503
    default_detail = "Composio is unavailable. Check the project key and its permissions, then try again."


def find_config(provider, toolkit, preferred):
    page = provider.auth_configs.list(toolkit_slug=toolkit, show_disabled=False, limit=100)
    configs = [
        config.id for config in page.items
        if config.toolkit.slug == toolkit and config.status == "ENABLED"
    ]
    if preferred in configs:
        return preferred, None
    if preferred:
        return None, "config_missing"
    if page.next_cursor or len(configs) > 1:
        return None, "select_config"
    return (configs[0], None) if configs else (None, "config_missing")


def active_connection(provider, toolkit, auth_config, user_id):
    accounts = provider.connected_accounts.list(
        toolkit_slugs=[toolkit], auth_config_ids=[auth_config], user_ids=[user_id],
        account_type="PRIVATE", statuses=["ACTIVE"], limit=100,
    )
    for account in accounts.items:
        if (account.toolkit.slug == toolkit and account.auth_config.id == auth_config
                and account.status == "ACTIVE" and not account.is_disabled
                and getattr(account, "user_id", user_id) == user_id):
            return account.id
    if accounts.next_cursor:
        raise ConnectionUnavailable()
    return None


class SocialConnection(APIView):
    def get(self, request, workspace_id, toolkit):
        return self.connection(request, workspace_id, toolkit)

    def post(self, request, workspace_id, toolkit):
        return self.connection(request, workspace_id, toolkit, create_link=True)

    def connection(self, request, workspace_id, toolkit, *, create_link=False):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        if toolkit not in TOOLKITS:
            raise Http404
        config_name = f"COMPOSIO_{toolkit.upper()}_AUTH_CONFIG_ID"
        values = configuration_values("COMPOSIO_API_KEY", "SOCIAL_STUDIO_COMPOSIO_NAMESPACE", config_name)
        if not values["COMPOSIO_API_KEY"]:
            return Response({"status": "key_missing"})

        try:
            provider = client({"key": values["COMPOSIO_API_KEY"]})
            auth_config, setup_status = find_config(provider, toolkit, values[config_name])
            if setup_status:
                return Response({"status": setup_status, "config_name": config_name})
            user_id = workspace_user(workspace, values["SOCIAL_STUDIO_COMPOSIO_NAMESPACE"])
            active = active_connection(provider, toolkit, auth_config, user_id)
            if create_link and not active:
                link = provider.connected_accounts.link(user_id, auth_config)
                url = urlsplit(link.redirect_url)
                if url.scheme != "https" or url.netloc != "connect.composio.dev" or not url.path.startswith("/link/"):
                    raise ValueError("Unexpected Composio Connect Link.")
                return Response({"status": "authorization_pending", "authorization_url": link.redirect_url})
        except Exception:
            # Provider exceptions may include request or account details.
            raise ConnectionUnavailable() from None

        if create_link:
            raise Conflict("This project already has an active account for this platform.")
        return Response({"status": "active" if active else "not_connected"})
