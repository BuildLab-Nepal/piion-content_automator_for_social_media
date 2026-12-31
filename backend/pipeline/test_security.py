from io import StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import Source, Workspace


@override_settings(DEMO_MODE=True)
class DemoBoundaryTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")

    def test_forwarded_host_must_be_loopback_for_demo_identity(self):
        denied = self.client.get("/api/workspaces/", HTTP_X_FORWARDED_HOST="unapproved.example")
        allowed = self.client.get("/api/workspaces/", HTTP_X_FORWARDED_HOST="localhost:3000")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(allowed.status_code, 200)

    @override_settings(API_MAX_STRUCTURED_BODY_BYTES=80)
    def test_oversized_json_is_rejected_before_creating_a_workspace(self):
        response = self.client.post("/api/workspaces/", {"name": "x" * 100, "slug": "over-limit"}, format="json")
        self.assertEqual(response.status_code, 413)
        self.assertFalse(Workspace.objects.filter(slug="over-limit").exists())

    @override_settings(PAPER_MAX_UPLOAD_BYTES=1024, PAPER_MULTIPART_OVERHEAD_BYTES=2048)
    def test_request_and_file_limits_reject_before_creating_a_paper(self):
        url = f"/api/workspaces/{self.workspace.pk}/sources/"
        for size, expected in [(1200, "file size limit"), (3500, "request limit")]:
            with self.subTest(size=size):
                file = SimpleUploadedFile("paper.pdf", b"x" * size, content_type="application/pdf")
                response = self.client.post(
                    url, {"kind": "paper", "title": "Over limit", "file": file}, format="multipart"
                )
                self.assertEqual(response.status_code, 413)
                self.assertIn(expected, response.json()["detail"])
        self.assertFalse(Source.objects.filter(title="Over limit").exists())
