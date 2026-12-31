from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import override_settings
from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from .models import DraftRevision, ReviewDecision, SourceItem, Workspace
from .render_worker import MAX_ATTEMPTS


@override_settings(DEMO_MODE=True, RENDER_PNG=True, BACKGROUND_RENDER=True)
class BackgroundRenderTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        workspace = Workspace.objects.get(slug="biiquiz")
        item = SourceItem.objects.filter(source__workspace=workspace).first()
        workspace_url = f"/api/workspaces/{workspace.pk}"
        with patch("pipeline.revisions.capture_png") as synchronous_capture:
            draft = self.client.post(f"{workspace_url}/items/{item.pk}/draft/", {}, format="json")
        synchronous_capture.assert_not_called()
        self.assertEqual(draft.status_code, 201)
        self.assertEqual(draft.data["render_status"], "pending")
        self.assertIsNone(draft.data["image_url"])
        self.draft_id = draft.data["id"]
        self.draft_url = f"{workspace_url}/drafts/{self.draft_id}"

    def worker_pass(self):
        output, errors = StringIO(), StringIO()
        call_command("render_drafts", stdout=output, stderr=errors, limit=1)
        return output.getvalue(), errors.getvalue()

    def test_worker_retries_and_approval_copies_the_exact_png(self):
        submit = {"revision": 1, "destinations": ["facebook"]}
        self.assertEqual(self.client.post(f"{self.draft_url}/submit/", submit, format="json").status_code, 409)
        pending = DraftRevision.objects.get(draft_id=self.draft_id, number=1)
        preview = b"fixture PNG"
        with patch("pipeline.render_worker.capture_png", side_effect=[ValidationError("temporary failure"), preview]) as render:
            self.assertIn("Rendered 1, failed 0, skipped 0.", self.worker_pass()[0])
        self.assertEqual(render.call_count, 2)

        ready = self.client.get(f"{self.draft_url}/").data
        self.assertEqual(ready["render_status"], "ready")
        self.assertEqual(self.client.get(ready["image_url"]).content, preview)
        completed = DraftRevision.objects.get(pk=pending.pk)
        self.assertNotEqual(completed.checksum, pending.checksum)

        result = self.client.post(f"{self.draft_url}/submit/", submit, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["revision"], 2)
        review = self.client.post(f"{self.draft_url}/approve/", {"revision": 2}, format="json")
        self.assertEqual(review.status_code, 200)
        self.assertEqual(self.client.get(review.data["image_url"]).content, preview)
        decision = ReviewDecision.objects.get(snapshot__draft_id=self.draft_id)
        self.assertEqual(decision.snapshot.number, 2)
        self.assertEqual(bytes(decision.snapshot.preview_png), preview)

        with patch("pipeline.render_worker.capture_png") as render:
            self.assertIn("Rendered 0, failed 0, skipped 0.", self.worker_pass()[0])
        render.assert_not_called()

    def test_edit_during_render_discards_obsolete_result(self):
        def render_replaced_revision(*args):
            result = self.client.patch(
                f"{self.draft_url}/", {"revision": 1, "title": "New revision card"}, format="json",
            )
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.data["render_status"], "pending")
            return b"obsolete PNG"

        with patch("pipeline.render_worker.capture_png", side_effect=render_replaced_revision):
            self.assertIn("Rendered 0, failed 0, skipped 1.", self.worker_pass()[0])
        old = DraftRevision.objects.get(draft_id=self.draft_id, number=1)
        self.assertIsNone(old.preview_png)
        self.assertIsNone(self.client.get(f"{self.draft_url}/").data["image_url"])

        with patch("pipeline.render_worker.capture_png", return_value=b"current PNG") as render:
            self.assertIn("Rendered 1, failed 0, skipped 0.", self.worker_pass()[0])
        self.assertIn("New revision card", render.call_args.args[0])
        current = self.client.get(f"{self.draft_url}/").data
        self.assertEqual(current["revision"], 2)
        self.assertEqual(self.client.get(current["image_url"]).content, b"current PNG")

    def test_capture_failure_has_a_bounded_attempt_count_per_pass(self):
        with patch("pipeline.render_worker.capture_png", side_effect=OSError("browser unavailable")) as render:
            output, errors = self.worker_pass()
        self.assertEqual(render.call_count, MAX_ATTEMPTS)
        self.assertIn("Rendered 0, failed 1, skipped 0.", output)
        self.assertIn("Another pass can retry", errors)
        self.assertEqual(self.client.get(f"{self.draft_url}/").data["render_status"], "pending")
