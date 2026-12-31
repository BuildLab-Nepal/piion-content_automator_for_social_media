import json
import os
import re
from dataclasses import dataclass, field

from django.conf import settings

from .composio_config import configuration_values, workspace_user


TOOLKIT_VERSION = "20261211_01"
# Verified read-only against Composio's tool schema at TOOLKIT_VERSION: required page_id; message is the
# caption; photo is a file_uploadable local path the SDK stages; published=True posts immediately.
PHOTO_POST_TOOL = "FACEBOOK_CREATE_PHOTO_POST"
POST_ID = re.compile(r"[0-9]{1,40}(_[0-9]{1,40})?")
PAGE_ID = re.compile(r"[1-9][0-9]{0,29}")
ACCOUNT_REFERENCE = re.compile(r"[A-Za-z0-9_-]{1,160}")
ACCOUNT_REFERENCE_FIELDS = ("user_id", "account_id")
CREATE_CONTENT_TASKS = frozenset({"CREATE_CONTENT", "PROFILE_PLUS_CREATE_CONTENT", "PROFILE_PLUS_FULL_CONTROL"})
REQUIRED_PERMISSIONS = frozenset({"pages_show_list", "pages_read_engagement", "pages_manage_posts"})
MAX_PAGE_REQUESTS = 5


class FacebookConfigurationError(Exception):
    pass


class FacebookProviderError(Exception):
    pass


@dataclass(frozen=True)
class FacebookBinding:
    user_id: str
    account_id: str
    page_id: str


@dataclass(frozen=True)
class FacebookConfiguration:
    key: str = field(repr=False)
    auth_config: str
    version: str
    binding: FacebookBinding


def composio_settings():
    """Project key, Facebook auth config and toolkit version, from the environment or env/local.env in demo mode."""
    values = configuration_values(
        "COMPOSIO_API_KEY", "COMPOSIO_FACEBOOK_AUTH_CONFIG_ID", "COMPOSIO_FACEBOOK_TOOLKIT_VERSION",
        defaults={"COMPOSIO_FACEBOOK_TOOLKIT_VERSION": TOOLKIT_VERSION},
    )
    key = values["COMPOSIO_API_KEY"]
    auth_config = values["COMPOSIO_FACEBOOK_AUTH_CONFIG_ID"]
    version = values["COMPOSIO_FACEBOOK_TOOLKIT_VERSION"]
    if not key or not ACCOUNT_REFERENCE.fullmatch(auth_config) or not re.fullmatch(r"[0-9]{8}_[0-9]{2}", version):
        raise FacebookConfigurationError
    return key, auth_config, version


def environment_binding(workspace_id):
    raw_bindings = os.environ.get("SOCIAL_STUDIO_FACEBOOK_BINDINGS", "").strip()
    if not raw_bindings:
        return None
    try:
        bindings = json.loads(raw_bindings)
        if not isinstance(bindings, dict):
            raise ValueError
        for workspace_key, binding in bindings.items():
            if not PAGE_ID.fullmatch(workspace_key) or not isinstance(binding, dict):
                raise ValueError
            if set(binding) != {"user_id", "account_id", "page_id"}:
                raise ValueError
            for name in ACCOUNT_REFERENCE_FIELDS:
                reference = binding[name]
                if not isinstance(reference, str) or not ACCOUNT_REFERENCE.fullmatch(reference):
                    raise ValueError
            if not isinstance(binding["page_id"], str) or not PAGE_ID.fullmatch(binding["page_id"]):
                raise ValueError
        # Distinct Composio principals and connected accounts keep each workspace's authorization independent.
        for name in ACCOUNT_REFERENCE_FIELDS:
            if len({entry[name] for entry in bindings.values()}) != len(bindings):
                raise ValueError
    except (ValueError, RecursionError):
        raise FacebookConfigurationError from None
    binding = bindings.get(str(workspace_id))
    return FacebookBinding(**binding) if binding is not None else None


def settings_for_workspace(workspace):
    # An operator-supplied binding takes precedence over the Page chosen in the studio.
    binding = environment_binding(workspace.pk)
    if binding is None:
        from .models import FacebookPage

        page = FacebookPage.objects.filter(workspace=workspace).first()
        if page is None:
            return None
        binding = FacebookBinding(workspace_user(workspace), page.account_ref, page.page_id)
    return FacebookConfiguration(*composio_settings(), binding)


def create_client(config):
    os.environ.setdefault("COMPOSIO_CACHE_DIR", str(settings.BASE_DIR.parent / "output" / "composio"))
    try:
        from composio import Composio

        return Composio(api_key=config.key, timeout=8, max_retries=0, allow_tracking=False)
    except (ImportError, RuntimeError, ValueError):
        raise FacebookProviderError from None


def create_upload_client(config, upload_dir):
    """Client that may upload files from upload_dir only (the server-staged approved PNG)."""
    os.environ.setdefault("COMPOSIO_CACHE_DIR", str(settings.BASE_DIR.parent / "output" / "composio"))
    try:
        from composio import Composio

        return Composio(
            api_key=config.key, timeout=30, max_retries=0, allow_tracking=False,
            toolkit_versions={"facebook": config.version},
            dangerously_allow_auto_upload_download_files=True,
            file_upload_dirs=[upload_dir], file_download_dir=upload_dir,
        )
    except (ImportError, RuntimeError, ValueError):
        raise FacebookProviderError from None


class FacebookProvider:
    def __init__(self, config, client):
        self.config = config
        self.client = client

    def connection_status(self):
        binding = self.config.binding
        try:
            account = self.client.connected_accounts.get(binding.account_id)
            if (
                account.id != binding.account_id
                or account.user_id != binding.user_id
                or account.toolkit.slug != "facebook"
                or account.auth_config.id != self.config.auth_config
            ):
                return "not_connected"
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404:
                return "not_connected"
            raise FacebookProviderError from None

        if getattr(account, "is_disabled", False):
            return "not_connected"
        if account.status == "ACTIVE":
            return "active"
        if account.status in {"INITIATED", "INITIALIZING"}:
            return "pending"
        return "expired" if account.status == "EXPIRED" else "not_connected"

    def read_tool(self, tool, arguments):
        binding = self.config.binding
        try:
            result = self.client.tools.execute(
                tool,
                user_id=binding.user_id,
                connected_account_id=binding.account_id,
                version=self.config.version,
                arguments=arguments,
            )
            if not isinstance(result, dict) or result.get("successful") is not True:
                raise ValueError
            body = result.get("data")
            if isinstance(body, str):
                body = json.loads(body)
            if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                raise ValueError
            return body
        except Exception:
            # Provider replies and exceptions can contain account metadata and credentials.
            raise FacebookProviderError from None

    def has_publish_permissions(self):
        permissions = self.read_tool("FACEBOOK_LIST_PERMISSIONS", {"status": "granted"})["data"]
        granted = {
            entry.get("permission") for entry in permissions
            if isinstance(entry, dict) and entry.get("status") == "granted" and isinstance(entry.get("permission"), str)
        }
        return REQUIRED_PERMISSIONS.issubset(granted)

    def pages(self):
        """Yield the connected account's Pages as {id, name, can_post}; Page tokens are never passed on."""
        arguments = {"fields": "id,name,tasks", "limit": 100}
        seen_cursors = set()
        for _ in range(MAX_PAGE_REQUESTS):
            body = self.read_tool("FACEBOOK_LIST_MANAGED_PAGES", arguments)
            for page in body["data"]:
                if not isinstance(page, dict):
                    continue
                page_id = str(page.get("id"))
                name = page.get("name")
                if not PAGE_ID.fullmatch(page_id) or not isinstance(name, str) or not name.strip():
                    continue
                tasks = page.get("tasks")
                may_create = isinstance(tasks, list) and any(
                    isinstance(task, str) and task in CREATE_CONTENT_TASKS for task in tasks
                )
                yield {"id": page_id, "name": name.strip()[:200], "can_post": may_create}

            paging = body.get("paging")
            if not isinstance(paging, dict) or not paging.get("next"):
                return
            cursors = paging.get("cursors")
            cursor = cursors.get("after") if isinstance(cursors, dict) else None
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                raise FacebookProviderError
            seen_cursors.add(cursor)
            arguments["after"] = cursor
        raise FacebookProviderError

    def verified_page(self):
        if not self.has_publish_permissions():
            return None
        target_id = self.config.binding.page_id
        for page in self.pages():
            if page["id"] == target_id:
                return {"id": page["id"], "name": page["name"]} if page["can_post"] else None
        return None


def create_photo_post(client, config, image_path, caption):
    """Send one Page photo post. Returns the raw tool result; the caller classifies it. Exceptions propagate."""
    binding = config.binding
    return client.tools.execute(
        PHOTO_POST_TOOL,
        user_id=binding.user_id,
        connected_account_id=binding.account_id,
        version=config.version,
        arguments={"page_id": binding.page_id, "message": caption, "photo": str(image_path), "published": True},
    )


def photo_post_reference(result):
    """(post id, public URL) from a successful tool result, or ("", "") when the reply has no usable ID."""
    body = result.get("data") if isinstance(result, dict) else None
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    if isinstance(body, dict) and isinstance(body.get("data"), dict) and "id" not in body:
        body = body["data"]
    if not isinstance(body, dict):
        return "", ""
    for name in ("post_id", "id"):
        value = str(body.get(name) or "")
        if POST_ID.fullmatch(value):
            return value, f"https://www.facebook.com/{value}"
    return "", ""
