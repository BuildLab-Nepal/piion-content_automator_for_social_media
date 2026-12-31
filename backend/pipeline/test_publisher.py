import os
from datetime import timedelta
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from .composio_config import workspace_user
from .facebook_provider import PHOTO_POST_TOOL, REQUIRED_PERMISSIONS, TOOLKIT_VERSION
from .models import Delivery, FacebookPage, LinkedInConnection, SourceItem, Workspace, WorkspaceMember
from .publisher import live_publishing_enabled, publish_due


PNG = b"approved PNG fixture"
SECRET = "sk-live-secret-token"
# Every value the code reads through configuration_values is pinned here, so no test reads env/local.env.
ENVIRON = {
    "SOCIAL_STUDIO_LIVE_PUBLISH": "0",
    "SOCIAL_STUDIO_FACEBOOK_BINDINGS": "",
    "SOCIAL_STUDIO_COMPOSIO_NAMESPACE": "tests",
    "COMPOSIO_API_KEY": "fixture-key",
    "COMPOSIO_FACEBOOK_AUTH_CONFIG_ID": "ac_facebook",
    "COMPOSIO_FACEBOOK_TOOLKIT_VERSION": TOOLKIT_VERSION,
    "COMPOSIO_LINKEDIN_AUTH_CONFIG_ID": "ac_linkedin",
    "COMPOSIO_LINKEDIN_TOOLKIT_VERSION": "20261210_00",
    "SOCIAL_STUDIO_LINKEDIN_AUTHOR": "urn:li:organization:42",
}


class ProviderTripwire(Exception):
    pass


def no_real_client(*args, **kwargs):
    raise ProviderTripwire("A test reached a real Composio client.")


@override_settings(DEMO_MODE=True, RENDER_PNG=False)
class PublisherTests(APITestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENVIRON))
        # Anything not explicitly mocked fails loudly instead of contacting Composio.
        self.enterContext(patch("pipeline.facebook_provider.create_client", side_effect=no_real_client))
        self.enterContext(patch("pipeline.facebook_provider.create_upload_client", side_effect=no_real_client))
        self.enterContext(patch("pipeline.live_api.client", side_effect=no_real_client))
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")
        self.base = f"/api/workspaces/{self.workspace.pk}"
        self.user_id = workspace_user(self.workspace)
        FacebookPage.objects.create(workspace=self.workspace, account_ref="ca_fb", page_id="1234567890", page_name="biiQuiz")

    # Helpers -----------------------------------------------------------------

    def live(self, value="1"):
        return patch.dict(os.environ, {"SOCIAL_STUDIO_LIVE_PUBLISH": value})

    def scheduled_draft(self, destinations=("facebook",)):
        item = SourceItem.objects.filter(source__workspace=self.workspace, draft__isnull=True).first()
        with patch("pipeline.revisions.capture_png", return_value=PNG):
            draft = self.client.post(f"{self.base}/items/{item.pk}/draft/", {}, format="json").data
        path = f"{self.base}/drafts/{draft['id']}"
        form = {
            "revision": draft["revision"], "destinations": list(destinations),
            "scheduled_at": (timezone.now() + timedelta(minutes=5)).isoformat(),
        }
        submitted = self.client.post(f"{path}/submit/", form, format="json")
        self.assertEqual(submitted.status_code, 200)
        form["revision"] = submitted.data["revision"]
        draft = submitted.data
        self.assertEqual(self.client.post(f"{path}/approve/", form, format="json").status_code, 200)
        response = self.client.post(f"{path}/schedule/", form, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return draft, path, response.data

    def due(self):
        return timezone.now() + timedelta(minutes=10)

    def facebook_provider(self):
        provider = Mock()
        provider.connected_accounts.get.return_value = SimpleNamespace(
            id="ca_fb", user_id=self.user_id, status="ACTIVE", is_disabled=False,
            toolkit=SimpleNamespace(slug="facebook"), auth_config=SimpleNamespace(id="ac_facebook"),
        )

        def execute(tool, *, user_id, connected_account_id, version, arguments):
            if tool == "FACEBOOK_LIST_PERMISSIONS":
                return {"successful": True, "data": {"data": [{"permission": p, "status": "granted"} for p in REQUIRED_PERMISSIONS]}}
            self.assertEqual(tool, "FACEBOOK_LIST_MANAGED_PAGES")
            return {"successful": True, "data": {"data": [{"id": "1234567890", "name": "biiQuiz", "tasks": ["CREATE_CONTENT"]}]}}

        provider.tools.execute.side_effect = execute
        return provider

    def run_facebook(self, upload_result=None, upload_error=None, provider=None):
        """One live pass with mocked Facebook clients; returns the upload client's execute mock."""
        uploader = Mock()
        seen = {}

        def post(tool, **kwargs):
            seen["png"] = Path(kwargs["arguments"]["photo"]).read_bytes()
            seen["dir"] = upload_dirs[-1]
            if upload_error:
                raise upload_error
            return upload_result

        upload_dirs = []

        def make_uploader(config, directory):
            upload_dirs.append(directory)
            return uploader

        uploader.tools.execute.side_effect = post
        with patch("pipeline.facebook_provider.create_client", return_value=provider or self.facebook_provider()), \
                patch("pipeline.facebook_provider.create_upload_client", side_effect=make_uploader):
            summary = publish_due(now=self.due(), live=True)
        return uploader.tools.execute, seen, summary

    # Mode switch --------------------------------------------------------------

    def test_live_switch_is_read_on_every_call_and_only_exact_one_enables(self):
        for value, expected in [("0", False), ("1", True), ("true", False), (" 1 ", True), ("yes", False), ("", False)]:
            with self.subTest(value=value), self.live(value):
                self.assertIs(live_publishing_enabled(), expected)

    def test_worker_picks_up_toggle_between_passes_without_restart(self):
        self.scheduled_draft()
        modes = []
        with patch("pipeline.management.commands.publish_due.publish_due", side_effect=lambda live: modes.append(live) or {}):
            with self.live("0"):
                call_command("publish_due", stdout=StringIO())
            with self.live("1"):
                call_command("publish_due", "--once", stdout=StringIO())
            with self.live("0"):
                call_command("publish_due", stdout=StringIO())
        self.assertEqual(modes, [False, True, False])

    def test_toggle_in_local_env_file_is_read_without_restart(self):
        os.environ.pop("SOCIAL_STUDIO_LIVE_PUBLISH")
        contents = {"text": "SOCIAL_STUDIO_LIVE_PUBLISH=0\n"}

        def read_text(path, *args, **kwargs):
            return contents["text"]

        with patch("pathlib.Path.read_text", read_text):
            self.assertFalse(live_publishing_enabled())
            contents["text"] = "OTHER=1\nSOCIAL_STUDIO_LIVE_PUBLISH=1\n"
            self.assertTrue(live_publishing_enabled())
            os.environ["SOCIAL_STUDIO_LIVE_PUBLISH"] = "0"  # An exported variable still wins over the file.
            self.assertFalse(live_publishing_enabled())

    # Mock mode ----------------------------------------------------------------

    def test_mock_mode_records_simulated_results_without_provider_calls(self):
        self.scheduled_draft(("facebook", "linkedin"))
        output = StringIO()
        with patch("pipeline.publisher.timezone.now", return_value=self.due()):
            call_command("publish_due", stdout=output)
        self.assertIn("simulated: 2 mock published", output.getvalue())
        rows = list(Delivery.objects.all())
        self.assertEqual({row.status for row in rows}, {Delivery.Status.MOCK_PUBLISHED})
        self.assertTrue(all(row.external_id.startswith("mock-") and row.sent_at and row.attempts == 1 for row in rows))
        self.assertEqual(publish_due(now=self.due()), {"stale": 0})

    def test_future_delivery_is_not_sent(self):
        self.scheduled_draft()
        self.assertEqual(publish_due(now=timezone.now(), live=False), {"stale": 0})
        self.assertEqual(Delivery.objects.get().status, Delivery.Status.SCHEDULED)

    def test_dispatch_mock_still_works(self):
        self.scheduled_draft()
        output = StringIO()
        call_command("dispatch_mock", include_future=True, stdout=output)
        self.assertIn("Recorded 1 mock delivery result(s).", output.getvalue())

    # Live Facebook ------------------------------------------------------------

    def test_live_facebook_posts_approved_png_to_chosen_page(self):
        draft, _, _ = self.scheduled_draft()
        execute, seen, summary = self.run_facebook({"successful": True, "data": {"id": "999", "post_id": "1234567890_555"}})
        execute.assert_called_once()
        args, kwargs = execute.call_args
        self.assertEqual(args, (PHOTO_POST_TOOL,))
        self.assertEqual(PHOTO_POST_TOOL, "FACEBOOK_CREATE_PHOTO_POST")
        self.assertEqual(kwargs["user_id"], self.user_id)
        self.assertEqual(kwargs["connected_account_id"], "ca_fb")
        self.assertEqual(kwargs["version"], TOOLKIT_VERSION)
        arguments = kwargs["arguments"]
        self.assertEqual(set(arguments), {"page_id", "message", "photo", "published"})
        self.assertEqual(arguments["page_id"], "1234567890")
        self.assertEqual(arguments["message"], draft["caption"])
        self.assertIs(arguments["published"], True)
        self.assertEqual(Path(arguments["photo"]).parent, Path(seen["dir"]))
        self.assertEqual(seen["png"], PNG)
        self.assertFalse(Path(seen["dir"]).exists())  # Staged file is removed after sending.
        delivery = Delivery.objects.get()
        self.assertEqual(summary, {"stale": 0, "published": 1})
        self.assertEqual(delivery.status, Delivery.Status.PUBLISHED)
        self.assertEqual(delivery.external_id, "1234567890_555")
        self.assertEqual(delivery.post_url, "https://www.facebook.com/1234567890_555")
        self.assertIsNotNone(delivery.sent_at)
        self.assertEqual(delivery.last_error, "")
        # A second pass finds nothing to do.
        execute, _, _ = self.run_facebook({"successful": True})
        execute.assert_not_called()

    def test_provider_rejection_is_failed_with_sanitised_reason(self):
        self.scheduled_draft()
        execute, _, _ = self.run_facebook({"successful": False, "error": f"OAuth token {SECRET} invalid", "data": {"token": SECRET}})
        execute.assert_called_once()
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.status, Delivery.Status.FAILED)
        self.assertIn("Facebook rejected the post", delivery.last_error)
        self.assertNotIn(SECRET, delivery.last_error)
        self.assertNotIn(SECRET, str(self.client.get(f"{self.base}/deliveries/").data))

    def test_exception_after_send_is_uncertain_and_never_retried_automatically(self):
        self.scheduled_draft()
        execute, _, _ = self.run_facebook(upload_error=TimeoutError(f"read timeout {SECRET}"))
        execute.assert_called_once()
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.status, Delivery.Status.UNCERTAIN)
        self.assertNotIn(SECRET, delivery.last_error)
        self.assertIn("may post twice", delivery.last_error)
        execute, _, summary = self.run_facebook({"successful": True})
        execute.assert_not_called()
        self.assertEqual(Delivery.objects.get().status, Delivery.Status.UNCERTAIN)
        self.assertEqual(Delivery.objects.get().attempts, 1)

    def test_composio_request_rejection_is_failed_not_uncertain(self):
        self.scheduled_draft()
        error = Exception(f"bad request {SECRET}")
        error.status_code = 400
        self.run_facebook(upload_error=error)
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.status, Delivery.Status.FAILED)
        self.assertNotIn(SECRET, delivery.last_error)

    def test_changed_connection_or_page_fails_before_sending(self):
        self.scheduled_draft()
        provider = self.facebook_provider()
        provider.connected_accounts.get.return_value = SimpleNamespace(
            id="ca_fb", user_id="someone-else", status="ACTIVE", is_disabled=False,
            toolkit=SimpleNamespace(slug="facebook"), auth_config=SimpleNamespace(id="ac_facebook"),
        )
        execute, _, _ = self.run_facebook({"successful": True}, provider=provider)
        execute.assert_not_called()
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.status, Delivery.Status.FAILED)
        self.assertIn("Reconnect", delivery.last_error)

    def test_unavailable_verification_is_retried_a_bounded_number_of_times(self):
        self.scheduled_draft()
        provider = Mock()
        provider.connected_accounts.get.side_effect = ConnectionError(SECRET)
        for attempt in range(1, 4):
            execute, _, _ = self.run_facebook({"successful": True}, provider=provider)
            execute.assert_not_called()
            delivery = Delivery.objects.get()
            self.assertEqual(delivery.attempts, attempt)
            self.assertNotIn(SECRET, delivery.last_error)
        self.assertEqual(delivery.status, Delivery.Status.FAILED)
        self.assertIn("Gave up after 3 attempts", delivery.last_error)

    def test_missing_png_fails(self):
        draft, _, _ = self.scheduled_draft()
        Delivery.objects.get().draft.snapshots.update(preview_png=None)
        execute, _, _ = self.run_facebook({"successful": True})
        execute.assert_not_called()
        self.assertIn("Rendered image missing", Delivery.objects.get().last_error)

    def test_stale_revision_fails(self):
        self.scheduled_draft()
        delivery = Delivery.objects.get()
        delivery.draft.revision += 1
        delivery.draft.save(update_fields=["revision"])
        execute, _, _ = self.run_facebook({"successful": True})
        execute.assert_not_called()
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.FAILED)
        self.assertIn("changed", delivery.last_error)

    def test_double_claim_sends_once(self):
        self.scheduled_draft()
        from . import publisher

        original = publisher.Delivery.objects.filter
        raced = []

        def racing_filter(*args, **kwargs):
            # A second worker claims the row between this worker's due query and its own claim.
            if kwargs.get("status") == Delivery.Status.SCHEDULED and "pk" in kwargs and not raced:
                raced.append(original(pk=kwargs["pk"]).update(status=Delivery.Status.SENDING, claimed_at=timezone.now()))
            return original(*args, **kwargs)

        with patch.object(publisher.Delivery.objects, "filter", side_effect=racing_filter):
            execute, _, summary = self.run_facebook({"successful": True, "data": {"post_id": "1_2"}})
        self.assertEqual(raced, [1])
        execute.assert_not_called()
        self.assertEqual(summary, {"stale": 0})
        self.assertEqual(Delivery.objects.get().attempts, 0)

    def test_worker_stopped_mid_send_becomes_uncertain(self):
        self.scheduled_draft()
        Delivery.objects.update(status=Delivery.Status.SENDING, claimed_at=timezone.now() - timedelta(hours=1))
        execute, _, summary = self.run_facebook({"successful": True})
        execute.assert_not_called()
        self.assertEqual(summary["stale"], 1)
        self.assertEqual(Delivery.objects.get().status, Delivery.Status.UNCERTAIN)

    def test_other_workspace_page_is_never_used(self):
        other = Workspace.objects.create(name="Other", slug="other", owner=self.workspace.owner)
        FacebookPage.objects.create(workspace=other, account_ref="ca_other", page_id="777", page_name="Other")
        self.scheduled_draft()
        execute, _, _ = self.run_facebook({"successful": True, "data": {"post_id": "1234567890_1"}})
        self.assertEqual(execute.call_args.kwargs["arguments"]["page_id"], "1234567890")
        self.assertEqual(execute.call_args.kwargs["connected_account_id"], "ca_fb")

    # Live LinkedIn ------------------------------------------------------------

    def test_live_linkedin_uses_shared_publish_path(self):
        connection = LinkedInConnection.objects.create(workspace=self.workspace, account_ref="ca_li")
        draft, _, _ = self.scheduled_draft(("linkedin",))
        provider = Mock()
        provider.connected_accounts.get.return_value = SimpleNamespace(
            id="ca_li", user_id=str(connection.user_ref), status="ACTIVE", is_disabled=False,
            auth_config=SimpleNamespace(id="ac_linkedin"), toolkit=SimpleNamespace(slug="linkedin"),
        )

        def execute(tool, *, arguments, **identities):
            self.assertEqual(tool, "LINKEDIN_CREATE_LINKED_IN_POST")
            self.assertEqual(identities["connected_account_id"], "ca_li")
            self.assertEqual(identities["version"], "20261210_00")
            self.assertEqual(arguments["author"], "urn:li:organization:42")
            self.assertEqual(arguments["commentary"], draft["caption"])
            self.assertEqual(Path(arguments["images"][0]).read_bytes(), PNG)
            return {"successful": True, "data": {"id": "urn:li:share:123"}}

        provider.tools.execute.side_effect = execute
        with patch("pipeline.live_api.client", return_value=provider):
            self.assertEqual(publish_due(now=self.due(), live=True), {"stale": 0, "published": 1})
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.external_id, "urn:li:share:123")
        self.assertEqual(delivery.post_url, "https://www.linkedin.com/feed/update/urn:li:share:123/")
        provider.tools.execute.assert_called_once()

    def test_unconnected_linkedin_fails_without_provider_call(self):
        self.scheduled_draft(("linkedin",))
        self.assertEqual(publish_due(now=self.due(), live=True), {"stale": 0, "failed": 1})
        self.assertIn("Connect LinkedIn", Delivery.objects.get().last_error)

    # API ----------------------------------------------------------------------

    def test_schedule_rejects_unready_destinations_only_when_live(self):
        item_ids = SourceItem.objects.filter(source__workspace=self.workspace).values_list("pk", flat=True)[:2]
        responses = []
        for item_id, value in zip(item_ids, ("1", "0")):
            with patch("pipeline.revisions.capture_png", return_value=PNG):
                draft = self.client.post(f"{self.base}/items/{item_id}/draft/", {}, format="json").data
            path = f"{self.base}/drafts/{draft['id']}"
            form = {"revision": draft["revision"], "destinations": ["facebook", "linkedin"],
                    "scheduled_at": (timezone.now() + timedelta(minutes=5)).isoformat()}
            form["revision"] = self.client.post(f"{path}/submit/", form, format="json").data["revision"]
            self.assertEqual(self.client.post(f"{path}/approve/", form, format="json").status_code, 200)
            with self.live(value):
                responses.append(self.client.post(f"{path}/schedule/", form, format="json"))
        live, simulated = responses
        self.assertEqual(live.status_code, 400)
        self.assertIn("LinkedIn: Connect LinkedIn in Platforms.", str(live.data["destinations"]))
        self.assertNotIn("Facebook", str(live.data["destinations"]))
        self.assertEqual(simulated.status_code, 201)
        warnings = {row["destination"]: row["warning"] for row in simulated.data}
        self.assertEqual(warnings, {"facebook": None, "linkedin": "Connect LinkedIn in Platforms."})
        with self.live("1"):
            pipeline = self.client.get(f"{self.base}/pipeline/").data
        self.assertIs(pipeline["live_publishing"], True)
        ready = {row["id"]: row["ready"] for row in pipeline["platforms"]}
        self.assertEqual(ready, {"facebook": True, "linkedin": False, "instagram": False, "tiktok": False})

    def test_retry_rules_and_owner_only(self):
        self.scheduled_draft(("facebook", "linkedin"))
        facebook, linkedin = Delivery.objects.order_by("destination")
        Delivery.objects.filter(pk=facebook.pk).update(status=Delivery.Status.FAILED, last_error="x")
        Delivery.objects.filter(pk=linkedin.pk).update(status=Delivery.Status.UNCERTAIN)
        url = f"{self.base}/deliveries/{{}}/retry/"

        reviewer = get_user_model().objects.create(username="reviewer")
        WorkspaceMember.objects.create(workspace=self.workspace, user=reviewer, role="reviewer")
        self.client.force_authenticate(reviewer)
        self.assertEqual(self.client.post(url.format(facebook.pk), {}, format="json").status_code, 403)
        self.client.force_authenticate(None)

        other = Workspace.objects.create(name="Other", slug="other", owner=self.workspace.owner)
        self.assertEqual(self.client.post(f"/api/workspaces/{other.pk}/deliveries/{facebook.pk}/retry/", {}, format="json").status_code, 404)

        retried = self.client.post(url.format(facebook.pk), {}, format="json")
        self.assertEqual(retried.status_code, 200)
        self.assertEqual((retried.data["status"], retried.data["last_error"]), ("scheduled", ""))
        self.assertEqual(self.client.post(url.format(facebook.pk), {}, format="json").status_code, 409)

        self.assertEqual(self.client.post(url.format(linkedin.pk), {}, format="json").status_code, 409)
        confirmed = self.client.post(url.format(linkedin.pk), {"confirm_not_posted": True}, format="json")
        self.assertEqual(confirmed.data["status"], "scheduled")

        listed = self.client.get(f"{self.base}/deliveries/").data[0]
        self.assertTrue({"status", "attempts", "last_error", "post_url", "sent_at"} <= set(listed))
