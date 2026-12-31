from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from .composio_config import workspace_user
from .models import LinkedInConnection, SocialDestination, SourceItem, Workspace
from .rss import NASA_FEED, parse_feed


@override_settings(DEMO_MODE=True)
class LiveFlowTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")
        self.base = f"/api/workspaces/{self.workspace.pk}"

    def test_import_and_refresh_keep_one_item(self):
        data = b"<rss><channel><item><title>Space</title><link>https://www.nasa.gov/space/</link><description><![CDATA[<b>News</b>]]></description></item></channel></rss>"
        items = parse_feed(data)
        with patch("pipeline.views.fetch_feed", return_value=items):
            feed = self.client.post(f"{self.base}/sources/", {"kind": "rss", "url": NASA_FEED, "title": "NASA"}, format="json")
            self.assertEqual(feed.status_code, 201)
            refreshed = self.client.post(f"{self.base}/sources/{feed.data['id']}/refresh/")
            self.assertEqual(refreshed.status_code, 200)
        imported = SourceItem.objects.get(source_id=feed.data["id"])
        self.assertEqual(imported.summary, "News")
        unsupported = self.client.post(f"{self.base}/sources/", {"kind": "rss", "url": "https://example.com/feed", "title": "Other"}, format="json")
        self.assertEqual(unsupported.status_code, 400)

    def test_only_approved_revision_sends_exact_png_once(self):
        connection = LinkedInConnection.objects.create(workspace=self.workspace, account_ref="ca_test")
        provider = Mock()
        provider.connected_accounts.get.return_value = SimpleNamespace(
            id=connection.account_ref, user_id=str(connection.user_ref), status="ACTIVE",
            auth_config=SimpleNamespace(id="ac_test"), toolkit=SimpleNamespace(slug="linkedin"),
        )
        settings = {"key": "fixture", "auth_config": "ac_test", "author": "urn:li:person:author", "version": "20261201_00"}

        def execute(tool, *, arguments, **identities):
            self.assertEqual(tool, "LINKEDIN_CREATE_LINKED_IN_POST")
            self.assertEqual(identities["connected_account_id"], connection.account_ref)
            self.assertEqual(arguments["author"], settings["author"])
            self.assertEqual(Path(arguments["images"][0]).read_bytes(), b"approved PNG fixture")
            return {"successful": True}

        provider.tools.execute.side_effect = execute
        item = SourceItem.objects.filter(source__workspace=self.workspace).first()
        with patch("pipeline.revisions.capture_png", return_value=b"approved PNG fixture"):
            draft = self.client.post(f"{self.base}/items/{item.pk}/draft/", {}, format="json").data
        draft_base = f"{self.base}/drafts/{draft['id']}"
        payload = {"revision": draft["revision"], "author": settings["author"]}
        with patch("pipeline.live_api.config", return_value=settings), patch("pipeline.live_api.client", return_value=provider):
            self.assertEqual(self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json").status_code, 409)
            provider.tools.execute.assert_not_called()
            self.assertEqual(self.client.post(f"{draft_base}/submit/", {"revision": draft["revision"]}, format="json").status_code, 200)
            self.assertEqual(self.client.post(f"{draft_base}/approve/", {"revision": draft["revision"]}, format="json").status_code, 200)
            sent = self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json")
            self.assertEqual(sent.data["status"], "published")
            self.assertEqual(self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json").status_code, 409)
            provider.tools.execute.assert_called_once()

    def test_selected_personal_profile_rechecks_connection_and_confirmation(self):
        destination = SocialDestination.objects.create(
            workspace=self.workspace, platform="linkedin", account_ref="ca_personal",
            auth_config_ref="ac_personal", profile_id="member", profile_name="Member",
        )
        provider = Mock()
        provider.connected_accounts.get.return_value = SimpleNamespace(
            id=destination.account_ref, user_id=workspace_user(self.workspace), status="ACTIVE",
            auth_config=SimpleNamespace(id=destination.auth_config_ref), toolkit=SimpleNamespace(slug="linkedin"),
        )
        provider.tools.proxy.return_value = SimpleNamespace(status=200, data={"sub": "member", "name": "Member"})
        provider.tools.execute.return_value = {"successful": True}
        config = {"key": "fixture", "auth_config": "", "author": "", "version": "20261210_00"}
        item = SourceItem.objects.filter(source__workspace=self.workspace).first()
        with patch("pipeline.revisions.capture_png", return_value=b"approved PNG fixture"):
            draft = self.client.post(f"{self.base}/items/{item.pk}/draft/", {}, format="json").data
        draft_base = f"{self.base}/drafts/{draft['id']}"
        revision = {"revision": draft["revision"]}
        self.assertEqual(self.client.post(f"{draft_base}/submit/", revision, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"{draft_base}/approve/", revision, format="json").status_code, 200)

        with patch("pipeline.live_api.config", return_value=config), patch("pipeline.live_api.client", return_value=provider):
            status = self.client.get(f"{self.base}/linkedin/")
            chosen = status.data["destinations"][0]
            self.assertEqual(chosen["label"], "Member")
            payload = {**revision, "author": chosen["author"], "destination": chosen["destination"]}
            self.assertEqual(self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json").status_code, 409)
            payload["selection_version"] = chosen["selection_version"]
            provider.tools.proxy.return_value.data["sub"] = "someone-else"
            self.assertEqual(self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json").status_code, 409)
            provider.tools.execute.assert_not_called()
            provider.tools.proxy.return_value.data["sub"] = "member"
            result = self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json")
            self.assertEqual(result.data["status"], "published")
            self.assertEqual(self.client.post(f"{draft_base}/publish-linkedin/", payload, format="json").status_code, 409)

        tool, = provider.tools.execute.call_args.args
        self.assertEqual(tool, "LINKEDIN_CREATE_LINKED_IN_POST")
        self.assertEqual(provider.tools.execute.call_args.kwargs["connected_account_id"], destination.account_ref)
        self.assertEqual(provider.tools.execute.call_args.kwargs["arguments"]["author"], "urn:li:person:member")
