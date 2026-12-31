import json
import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from .composio_config import workspace_user
from .facebook_provider import REQUIRED_PERMISSIONS, TOOLKIT_VERSION
from .models import FacebookPage, Workspace, WorkspaceMember


class FacebookStatusTests(APITestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("facebook-owner")
        self.client.force_authenticate(user=self.owner)
        self.workspaces = [Workspace.objects.create(name=f"Project {index}", slug=f"project-{index}", owner=self.owner) for index in range(1, 7)]
        self.bindings = {
            str(workspace.pk): {"user_id": f"workspace-{workspace.pk}", "account_id": f"ca_{workspace.pk}", "page_id": str(10000 + workspace.pk)}
            for workspace in self.workspaces
        }
        self.by_account = {binding["account_id"]: binding for binding in self.bindings.values()}
        self.environ = {"SOCIAL_STUDIO_FACEBOOK_BINDINGS": json.dumps(self.bindings), "COMPOSIO_API_KEY": "fixture-key", "COMPOSIO_FACEBOOK_AUTH_CONFIG_ID": "ac_test", "COMPOSIO_FACEBOOK_TOOLKIT_VERSION": TOOLKIT_VERSION}
        self.provider = Mock()
        self.provider.connected_accounts.get.side_effect = self.get_account
        self.provider.tools.execute.side_effect = self.execute_tool
        self.mock_client = self.enterContext(patch("pipeline.facebook_api.create_client", return_value=self.provider))
        self.enterContext(patch.dict(os.environ, self.environ))

    def path(self, workspace=None):
        return f"/api/workspaces/{(workspace or self.workspaces[0]).pk}/facebook/"

    def get_account(self, account_id):
        binding = self.by_account[account_id]
        return SimpleNamespace(id=account_id, user_id=binding["user_id"], status="ACTIVE", is_disabled=False,
                               toolkit=SimpleNamespace(slug="facebook"), auth_config=SimpleNamespace(id="ac_test"))

    def execute_tool(self, tool, *, user_id, connected_account_id, version, arguments):
        binding = self.by_account[connected_account_id]
        self.assertEqual(user_id, binding["user_id"])
        self.assertEqual(version, TOOLKIT_VERSION)
        if tool == "FACEBOOK_LIST_PERMISSIONS":
            self.assertEqual(arguments, {"status": "granted"})
            data = [{"permission": permission, "status": "granted"} for permission in REQUIRED_PERMISSIONS]
        else:
            self.assertEqual(tool, "FACEBOOK_LIST_MANAGED_PAGES")
            self.assertEqual(arguments["fields"], "id,name,tasks")
            data = [{"id": binding["page_id"], "name": f"Page {binding['page_id']}", "tasks": ["PROFILE_PLUS_CREATE_CONTENT"], "access_token": "must-be-redacted"}]
        return {"successful": True, "data": {"data": data}}

    def test_six_workspaces_verify_only_their_own_page(self):
        for workspace in self.workspaces:
            with self.subTest(workspace=workspace.pk):
                response = self.client.get(self.path(workspace))
                page_id = self.bindings[str(workspace.pk)]["page_id"]
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, {"configured": True, "status": "ready", "page": {"id": page_id, "name": f"Page {page_id}"}})
                self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(self.provider.connected_accounts.get.call_count, 6)
        self.assertEqual(self.provider.tools.execute.call_count, 12)

    def test_denies_nonmembers_and_editors_before_calling_provider(self):
        editor = get_user_model().objects.create_user("facebook-editor")
        WorkspaceMember.objects.create(workspace=self.workspaces[0], user=editor, role=WorkspaceMember.Role.EDITOR)
        self.client.force_authenticate(user=editor)
        self.assertEqual(self.client.get(self.path()).status_code, 403)
        self.assertEqual(self.client.get(self.path(self.workspaces[1])).status_code, 404)
        self.mock_client.assert_not_called()

    def test_unconfigured_workspace_does_not_call_provider(self):
        with patch.dict(os.environ, {"SOCIAL_STUDIO_FACEBOOK_BINDINGS": "{}"}):
            response = self.client.get(self.path())
        self.assertEqual(response.data, {"configured": False, "status": "not_configured", "page": None})
        self.mock_client.assert_not_called()

    def test_rejects_an_account_from_another_workspace_and_reports_expiry(self):
        first, second = [self.bindings[str(workspace.pk)] for workspace in self.workspaces[:2]]
        mismatched = self.get_account(first["account_id"])
        mismatched.user_id = second["user_id"]
        self.provider.connected_accounts.get.side_effect = None
        self.provider.connected_accounts.get.return_value = mismatched
        self.assertEqual(self.client.get(self.path()).data["status"], "not_connected")
        mismatched.user_id = first["user_id"]
        mismatched.status = "EXPIRED"
        self.assertEqual(self.client.get(self.path()).data["status"], "expired")
        self.provider.tools.execute.assert_not_called()

    def test_needs_granted_publish_permission_and_create_content_task(self):
        page_id = self.bindings[str(self.workspaces[0].pk)]["page_id"]
        self.provider.tools.execute.side_effect = [
            {"successful": True, "data": {"data": [{"permission": "pages_manage_posts", "status": "declined"}]}},
        ]
        self.assertEqual(self.client.get(self.path()).data["status"], "page_unavailable")
        self.provider.tools.execute.assert_called_once()

        permissions = [{"permission": permission, "status": "granted"} for permission in REQUIRED_PERMISSIONS]
        self.provider.tools.execute.side_effect = [
            {"successful": True, "data": {"data": permissions}},
            {"successful": True, "data": {"data": [{"id": page_id, "name": "Read-only Page", "tasks": ["ANALYZE"]}]}},
        ]
        self.assertEqual(self.client.get(self.path()).data["status"], "page_unavailable")

    def test_uses_provider_cursor_and_redacts_failed_verification(self):
        page_id = self.bindings[str(self.workspaces[0].pk)]["page_id"]
        permissions = [{"permission": permission, "status": "granted"} for permission in REQUIRED_PERMISSIONS]
        self.provider.tools.execute.side_effect = [
            {"successful": True, "data": json.dumps({"data": permissions})},
            {"successful": True, "data": {"data": [], "paging": {"next": "https://example.test/next", "cursors": {"after": "opaque-cursor"}}}},
            {"successful": True, "data": {"data": [{"id": page_id, "name": "Second response", "tasks": ["CREATE_CONTENT"]}]}},
        ]
        self.assertEqual(self.client.get(self.path()).data["page"]["id"], page_id)
        self.assertEqual(self.provider.tools.execute.call_args.kwargs["arguments"]["after"], "opaque-cursor")

        self.provider.tools.execute.side_effect = RuntimeError("private provider detail")
        response = self.client.get(self.path())
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private provider detail", response.content.decode())

    def test_duplicate_connected_account_configuration_is_rejected(self):
        self.bindings[str(self.workspaces[1].pk)]["account_id"] = self.bindings[str(self.workspaces[0].pk)]["account_id"]
        with patch.dict(os.environ, {"SOCIAL_STUDIO_FACEBOOK_BINDINGS": json.dumps(self.bindings)}):
            self.assertEqual(self.client.get(self.path()).status_code, 503)
        self.mock_client.assert_not_called()


class FacebookPageSetupTests(APITestCase):
    """Owners choose the Page in the studio after authorizing Facebook through Composio."""

    def setUp(self):
        self.owner = get_user_model().objects.create_user("facebook-setup-owner")
        self.client.force_authenticate(user=self.owner)
        self.workspace = Workspace.objects.create(name="biiQuiz", slug="biiquiz-setup", owner=self.owner)
        self.other = Workspace.objects.create(name="Other", slug="other-setup", owner=self.owner)
        self.user_id = workspace_user(self.workspace)
        self.enterContext(patch.dict(os.environ, {"COMPOSIO_API_KEY": "fixture-key", "COMPOSIO_FACEBOOK_AUTH_CONFIG_ID": "ac_test"}))
        os.environ.pop("SOCIAL_STUDIO_FACEBOOK_BINDINGS", None)
        self.accounts = {self.user_id: "ca_owner"}
        self.pages = [
            {"id": "111", "name": "biiQuiz", "tasks": ["CREATE_CONTENT"], "access_token": "must-be-redacted"},
            {"id": "222", "name": "Read only", "tasks": ["ANALYZE"]},
        ]
        self.provider = Mock()
        self.provider.connected_accounts.list.side_effect = self.list_accounts
        self.provider.connected_accounts.get.side_effect = self.get_account
        self.provider.tools.execute.side_effect = self.execute_tool
        self.mock_client = self.enterContext(patch("pipeline.facebook_api.create_client", return_value=self.provider))

    def account(self, user_id, account_id):
        return SimpleNamespace(id=account_id, user_id=user_id, status="ACTIVE", is_disabled=False,
                               toolkit=SimpleNamespace(slug="facebook"), auth_config=SimpleNamespace(id="ac_test"))

    def list_accounts(self, *, user_ids, **filters):
        self.assertEqual(filters["auth_config_ids"], ["ac_test"])
        items = [self.account(user, account) for user, account in self.accounts.items() if user in user_ids]
        return SimpleNamespace(items=items, next_cursor=None)

    def get_account(self, account_id):
        user_id = next(user for user, account in self.accounts.items() if account == account_id)
        return self.account(user_id, account_id)

    def execute_tool(self, tool, *, user_id, connected_account_id, version, arguments):
        self.assertEqual((user_id, connected_account_id), (self.user_id, "ca_owner"))
        if tool == "FACEBOOK_LIST_PERMISSIONS":
            return {"successful": True, "data": {"data": [{"permission": p, "status": "granted"} for p in REQUIRED_PERMISSIONS]}}
        return {"successful": True, "data": {"data": self.pages}}

    def path(self, workspace=None, resource="facebook/pages"):
        return f"/api/workspaces/{(workspace or self.workspace).pk}/{resource}/"

    def test_lists_pages_without_tokens_and_assigns_a_postable_page(self):
        listing = self.client.get(self.path())
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["status"], "connected")
        self.assertEqual(listing.data["pages"], [
            {"id": "111", "name": "biiQuiz", "can_post": True},
            {"id": "222", "name": "Read only", "can_post": False},
        ])
        self.assertNotIn("must-be-redacted", listing.content.decode())
        self.assertNotIn("ca_owner", listing.content.decode())

        saved = self.client.post(self.path(), {"page_id": "111"}, format="json")
        self.assertEqual(saved.status_code, 200)
        stored = FacebookPage.objects.get(workspace=self.workspace)
        self.assertEqual((stored.account_ref, stored.page_id, stored.page_name), ("ca_owner", "111", "biiQuiz"))
        self.assertEqual(self.client.get(self.path()).data["selected"], "111")

        status = self.client.get(self.path(resource="facebook"))
        self.assertEqual(status.data, {"configured": True, "status": "ready", "page": {"id": "111", "name": "biiQuiz"}})

    def test_rejects_pages_the_account_cannot_post_to_or_does_not_manage(self):
        for page_id in ["222", "999", "not-a-page"]:
            with self.subTest(page_id=page_id):
                self.assertEqual(self.client.post(self.path(), {"page_id": page_id}, format="json").status_code, 400)
        self.assertFalse(FacebookPage.objects.exists())

    def test_requires_this_workspaces_own_connection(self):
        # The other workspace has a different Composio user and no connection of its own.
        listing = self.client.get(self.path(self.other))
        self.assertEqual(listing.data["status"], "not_connected")
        self.assertEqual(self.provider.connected_accounts.list.call_args.kwargs["user_ids"], [workspace_user(self.other)])
        self.assertEqual(self.client.post(self.path(self.other), {"page_id": "111"}, format="json").status_code, 409)
        self.provider.tools.execute.assert_not_called()

    def test_requires_publish_permission(self):
        self.provider.tools.execute.side_effect = lambda tool, **kwargs: {"successful": True, "data": {"data": []}}
        self.assertFalse(self.client.get(self.path()).data["permissions"])
        self.assertEqual(self.client.post(self.path(), {"page_id": "111"}, format="json").status_code, 409)

    def test_missing_configuration_and_non_owners(self):
        with patch.dict(os.environ, {"COMPOSIO_API_KEY": ""}):
            self.assertEqual(self.client.get(self.path()).data["status"], "not_configured")
        self.mock_client.assert_not_called()
        editor = get_user_model().objects.create_user("facebook-setup-editor")
        WorkspaceMember.objects.create(workspace=self.workspace, user=editor, role=WorkspaceMember.Role.EDITOR)
        self.client.force_authenticate(user=editor)
        self.assertEqual(self.client.get(self.path()).status_code, 403)
        self.assertEqual(self.client.post(self.path(), {"page_id": "111"}, format="json").status_code, 403)
        self.mock_client.assert_not_called()

    def test_provider_failure_is_redacted(self):
        self.provider.connected_accounts.list.side_effect = RuntimeError("secret provider detail")
        response = self.client.get(self.path())
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret provider detail", response.content.decode())
