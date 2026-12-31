from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import OWNER_ROLES, workspace_for
from .composio_config import workspace_user
from .facebook_provider import (
    ACCOUNT_REFERENCE,
    PAGE_ID,
    FacebookBinding,
    FacebookConfiguration,
    FacebookConfigurationError,
    FacebookProvider,
    FacebookProviderError,
    composio_settings,
    create_client,
    settings_for_workspace,
)
from .models import FacebookPage
from .social_connections import active_connection
from .views import Conflict


NO_STORE = {"Cache-Control": "private, no-store"}


class FacebookUnavailable(APIException):
    status_code = 503
    default_detail = "Facebook Page verification is unavailable. Check the server connection settings and try again."


class FacebookStatus(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        page = None
        status = "not_configured"
        try:
            config = settings_for_workspace(workspace)
            if config:
                provider = FacebookProvider(config, create_client(config))
                status = provider.connection_status()
                if status == "active":
                    page = provider.verified_page()
                    status = "ready" if page else "page_unavailable"
        except (FacebookConfigurationError, FacebookProviderError):
            raise FacebookUnavailable from None
        return Response({"configured": config is not None, "status": status, "page": page}, headers=NO_STORE)


def available_pages(workspace):
    """Pages that this workspace's own Composio connection can see. Other workspaces' accounts are never listed."""
    selected = FacebookPage.objects.filter(workspace=workspace).values_list("page_id", flat=True).first()
    result = {"status": "not_configured", "permissions": False, "pages": [], "selected": selected, "account": None}
    try:
        key, auth_config, version = composio_settings()
    except FacebookConfigurationError:
        return result
    user_id = workspace_user(workspace)
    try:
        client = create_client(FacebookConfiguration(key, auth_config, version, FacebookBinding(user_id, "", "")))
        account_id = active_connection(client, "facebook", auth_config, user_id)
        if not account_id:
            return {**result, "status": "not_connected"}
        if not isinstance(account_id, str) or not ACCOUNT_REFERENCE.fullmatch(account_id):
            raise FacebookProviderError
        provider = FacebookProvider(FacebookConfiguration(key, auth_config, version, FacebookBinding(user_id, account_id, "")), client)
        permissions = provider.has_publish_permissions()
        pages = list(provider.pages())
    except Exception:
        # Provider exceptions may include account details or credentials.
        raise FacebookUnavailable from None
    return {**result, "status": "connected", "permissions": permissions, "pages": pages, "account": account_id}


class FacebookPages(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        result = available_pages(workspace)
        result.pop("account")
        return Response(result, headers=NO_STORE)

    def post(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        page_id = request.data.get("page_id") if isinstance(request.data, dict) else None
        if not isinstance(page_id, str) or not PAGE_ID.fullmatch(page_id):
            raise ValidationError({"page_id": "Choose a Facebook Page."})
        result = available_pages(workspace)
        if result["status"] == "not_configured":
            raise Conflict("Add the Composio project key and Facebook auth config, then try again.")
        if result["status"] != "connected":
            raise Conflict("Connect Facebook for this project in Integrations first.")
        if not result["permissions"]:
            raise Conflict("Reconnect Facebook and grant permission to manage and publish Page posts.")
        page = next((entry for entry in result["pages"] if entry["id"] == page_id), None)
        if page is None or not page["can_post"]:
            raise ValidationError({"page_id": "Choose a Page that the connected account can post to."})
        FacebookPage.objects.update_or_create(
            workspace=workspace,
            defaults={"account_ref": result["account"], "page_id": page["id"], "page_name": page["name"]},
        )
        return Response({"page": {"id": page["id"], "name": page["name"]}}, headers=NO_STORE)
