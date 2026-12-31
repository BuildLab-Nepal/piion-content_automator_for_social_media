from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from .composio_config import workspace_user
from .models import SocialDestination, Workspace, WorkspaceMember


@override_settings(DEMO_MODE=False, SECURE_SSL_REDIRECT=False)
class IntegrationTests(APITestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user(username="integration-owner")
        self.other = users.create_user(username="other-owner")
        self.workspace = Workspace.objects.create(name="One", slug="one", owner=self.owner)
        self.second = Workspace.objects.create(name="Two", slug="two", owner=self.owner)
        self.client.force_authenticate(self.owner)
        self.provider = Mock()
        self.accounts = {}
        self.provider.connected_accounts.get.side_effect = self.accounts.__getitem__
        self.create_client = self.enterContext(
            patch("pipeline.integrations_api.create_client", return_value=self.provider)
        )
        self.enterContext(patch("pipeline.integrations_api.configuration_values", side_effect=lambda *names: {
            name: "project-key-fixture" if name == "COMPOSIO_API_KEY" else "" for name in names
        }))

    def path(self, platform="instagram", workspace=None):
        base = f"/api/workspaces/{(workspace or self.workspace).pk}/integrations/"
        return f"{base}{platform}/" if platform else base

    def authorize(self, platform, account, workspace=None, *, config="ac_fixture"):
        workspace = workspace or self.workspace
        self.provider.create.return_value.authorize.return_value = SimpleNamespace(
            id=account, redirect_url="https://connect.composio.dev/link/ln_fixture",
        )
        self.accounts[account] = SimpleNamespace(
            id=account, toolkit=SimpleNamespace(slug=platform), user_id=workspace_user(workspace),
            auth_config=SimpleNamespace(id=config), status="INITIATED", is_disabled=False,
        )
        response = self.client.post(self.path(platform, workspace))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(account, str(response.data))
        return self.accounts[account]

    def confirm(self, data, *, platform="instagram", workspace=None):
        candidate = data["candidate"]
        return self.client.patch(self.path(platform, workspace), {
            "attempt": candidate["attempt"], "profile": candidate["id"],
        }, format="json")

    def test_verify_select_replace_remove_and_reuse(self):
        first = self.authorize("instagram", "ca_first")
        pending = self.client.get(self.path())
        self.assertEqual(pending.data["authorization_status"], "initiated")
        self.provider.tools.proxy.assert_not_called()

        first.status = "ACTIVE"
        self.provider.tools.proxy.return_value = SimpleNamespace(status=200, data={"id": "123", "username": "first"})
        proposed = self.client.get(self.path()).data
        self.assertEqual(proposed["candidate"]["name"], "first")
        self.assertEqual(self.confirm(proposed).status_code, 200)

        second = self.authorize("instagram", "ca_second")
        second.status = "EXPIRED"
        expired = self.client.get(self.path()).data
        self.assertEqual(expired["authorization_status"], "expired")
        self.assertEqual(expired["selected"]["name"], "first")
        second.status = "ACTIVE"
        self.provider.tools.proxy.return_value = SimpleNamespace(status=200, data={"id": "456", "username": "next"})
        replacement = self.client.get(self.path()).data
        self.assertEqual(self.confirm(proposed).status_code, 409)
        self.assertEqual(self.confirm(replacement).data["selected"]["name"], "next")

        self.assertEqual(self.client.delete(self.path()).status_code, 204)
        self.provider.connected_accounts.delete.assert_not_called()
        reuse = self.client.get(self.path()).data
        self.assertIsNone(reuse["selected"])
        self.assertEqual(reuse["candidate"]["name"], "next")
        self.assertEqual(self.confirm(reuse).status_code, 200)
        self.assertEqual(SocialDestination.objects.get().account_ref, "ca_second")

    def test_project_and_platform_isolation(self):
        account = self.authorize("linkedin", "ca_linkedin")
        account.status = "ACTIVE"
        self.provider.tools.proxy.return_value = SimpleNamespace(status=200, data={"sub": "person", "name": "LinkedIn member"})
        profile = self.client.get(self.path("linkedin")).data
        self.assertEqual(self.confirm(profile, platform="linkedin", workspace=self.second).status_code, 409)
        self.assertEqual(self.confirm(profile, platform="instagram").status_code, 409)
        account.user_id = workspace_user(self.second)
        self.assertEqual(self.confirm(profile, platform="linkedin").status_code, 409)
        account.user_id = workspace_user(self.workspace)
        self.assertEqual(self.confirm(profile, platform="linkedin").status_code, 200)
        first = self.client.get(self.path(None)).data["platforms"][0]
        second = self.client.get(self.path(None, self.second)).data["platforms"][0]
        self.assertEqual(first["selected"]["name"], "LinkedIn member")
        self.assertIsNone(second["selected"])

    def test_roles_and_unsupported_toolkits_cannot_manage_connections(self):
        self.assertEqual(self.client.post(self.path("reddit")).status_code, 404)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.path(None)).status_code, 404)
        for role in WorkspaceMember.Role.values:
            WorkspaceMember.objects.update_or_create(workspace=self.workspace, user=self.other, defaults={"role": role})
            self.assertEqual(self.client.get(self.path(None)).status_code, 403)
            self.assertEqual(self.client.post(self.path()).status_code, 403)
            self.assertEqual(self.client.patch(self.path(), {}, format="json").status_code, 403)
            self.assertEqual(self.client.delete(self.path()).status_code, 403)
        self.create_client.assert_not_called()

    def test_tiktok_uses_custom_auth_and_verifies_profile_with_read_only_request(self):
        self.provider.auth_configs.list.return_value = SimpleNamespace(items=[], next_cursor=None)
        self.assertEqual(self.client.get(self.path("tiktok")).data["status"], "config_missing")
        self.assertEqual(self.client.post(self.path("tiktok")).status_code, 409)
        self.provider.create.assert_not_called()
        cfg = SimpleNamespace(id="ac_tiktok", toolkit=SimpleNamespace(slug="tiktok"), status="ENABLED", type="custom")
        self.provider.auth_configs.list.return_value.items = [cfg]
        account = self.authorize("tiktok", "ca_tiktok", config="ac_tiktok")
        self.provider.create.assert_called_once_with(
            user_id=workspace_user(self.workspace), toolkits=["tiktok"], manage_connections=False,
            auth_configs={"tiktok": "ac_tiktok"},
        )
        account.status = "ACTIVE"
        self.provider.tools.proxy.return_value = SimpleNamespace(status=200, data={
            "error": {"code": "ok"}, "data": {"user": {"open_id": "creator-id", "display_name": "Video creator"}},
        })
        profile = self.client.get(self.path("tiktok")).data
        self.assertEqual(profile["candidate"]["name"], "Video creator")
        self.provider.tools.proxy.assert_called_once_with(
            endpoint="https://open.tiktokapis.com/v2/user/info/", method="GET", connected_account_id="ca_tiktok",
            parameters=[{"type": "query", "name": "fields", "value": "open_id,display_name"}],
        )
        self.provider.tools.proxy.side_effect = RuntimeError("provider-internal-token")
        failure = self.client.get(self.path("tiktok"))
        self.assertEqual(failure.status_code, 503)
        self.assertNotIn("provider-internal-token", str(failure.data))
