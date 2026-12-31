from datetime import timedelta
from io import BytesIO, StringIO

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from rest_framework.test import APITestCase

from .models import Delivery, Draft, Workspace


def pdf_with_text():
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 14 Tf 40 730 Td (Education research fixture) Tj ET")
    page[NameObject("/Contents")] = content
    output = BytesIO()
    writer.write(output)
    return SimpleUploadedFile("research.pdf", output.getvalue(), content_type="application/pdf")


@override_settings(DEMO_MODE=True)
class StudioWorkflowTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")
        self.path = f"/api/workspaces/{self.workspace.pk}"

    def test_intake_review_schedule_and_mock_publish(self):
        uploaded = self.client.post(
            f"{self.path}/sources/",
            {"kind": "paper", "title": "Research paper", "file": pdf_with_text()},
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.data)
        items = self.client.get(f"{self.path}/items/").data
        paper = next(item for item in items if item["source"] == "Research paper")
        self.assertEqual(paper["page"], 1)
        self.assertIn("Education research fixture", paper["summary"])
        generated = self.client.post(f"{self.path}/items/{paper['id']}/draft/", {}, format="json")
        self.assertEqual(generated.status_code, 201, generated.data)
        draft = generated.data
        draft_path = f"{self.path}/drafts/{draft['id']}"
        self.assertContains(self.client.get(draft["preview_url"]), "Education research fixture")
        if settings.RENDER_PNG:
            image = self.client.get(draft["image_url"])
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image["Content-Type"], "image/png")
            self.assertEqual(image["Cache-Control"], "private, no-store")
            self.assertTrue(image.content.startswith(bytes.fromhex("89504e470d0a1a0a")))
        when = (timezone.now() + timedelta(hours=1)).isoformat()
        form = {"revision": draft["revision"], "scheduled_at": when, "destinations": ["facebook", "linkedin"]}
        self.assertEqual(self.client.post(f"{draft_path}/schedule/", form, format="json").status_code, 409)
        self.assertEqual(self.client.post(f"{draft_path}/submit/", form, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"{draft_path}/approve/", {}, format="json").status_code, 400)
        self.assertEqual(self.client.post(f"{draft_path}/approve/", form, format="json").status_code, 200)
        naive_time = {**form, "scheduled_at": (timezone.now() + timedelta(hours=1)).replace(tzinfo=None).isoformat()}
        self.assertEqual(self.client.post(f"{draft_path}/schedule/", naive_time, format="json").status_code, 400)
        self.assertEqual(self.client.post(f"{draft_path}/schedule/", form, format="json").status_code, 201)
        self.assertEqual(self.client.post(f"{draft_path}/schedule/", form, format="json").status_code, 200)
        call_command("dispatch_mock", include_future=True, stdout=StringIO())
        call_command("dispatch_mock", include_future=True, stdout=StringIO())
        deliveries = self.client.get(f"{self.path}/deliveries/").data
        self.assertEqual({delivery["destination"] for delivery in deliveries}, {"facebook", "linkedin"})
        self.assertEqual({delivery["status"] for delivery in deliveries}, {Delivery.Status.MOCK_PUBLISHED})

    def test_stale_revision_and_project_boundary(self):
        other = Workspace.objects.create(
            name="Private", slug="private", owner=get_user_model().objects.create(username="other"),
        )
        self.assertEqual(self.client.get(f"/api/workspaces/{other.pk}/items/").status_code, 404)
        item = self.client.get(f"{self.path}/items/").data[0]
        generated = self.client.post(f"{self.path}/items/{item['id']}/draft/", {}, format="json").data
        draft_path = f"{self.path}/drafts/{generated['id']}"
        self.assertEqual(self.client.post(f"{draft_path}/submit/", {"revision": 1}, format="json").status_code, 200)
        revised = self.client.patch(
            f"{draft_path}/", {"caption": "Updated caption", "title": "<script>Bad</script>"}, format="json",
        ).data
        self.assertEqual(revised["revision"], 2)
        self.assertEqual(revised["status"], Draft.Status.DRAFT)
        self.assertEqual(self.client.post(f"{draft_path}/approve/", {"revision": 1}, format="json").status_code, 409)
        self.assertContains(self.client.get(revised["preview_url"]), "&lt;script&gt;Bad&lt;/script&gt;")


@override_settings(DEMO_MODE=True, RENDER_PNG=False)
class TrustedTemplateTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")
        self.path = f"/api/workspaces/{self.workspace.pk}"

    def test_select_validate_activate_and_render_catalog_template(self):
        registry = self.client.get(f"{self.path}/templates/").data
        catalog = {item["key"]: item for item in registry["catalog"]}
        self.assertTrue({"news-card", "tip-card", "insight-card"}.issubset(catalog))
        self.assertGreaterEqual(len(catalog), 73)
        unknown = self.client.post(f"{self.path}/templates/", {"catalog_key": "untrusted.html"}, format="json")
        self.assertEqual(unknown.status_code, 400)
        template = self.client.post(
            f"{self.path}/templates/", {"catalog_key": "tip-card"}, format="json",
        ).data
        versions = f"{self.path}/templates/{template['id']}/versions/"
        custom_html = self.client.post(versions, {"format": "square", "html": "<script></script>"}, format="json")
        self.assertEqual(custom_html.status_code, 400)
        invalid_color = self.client.post(versions, {"format": "square", "primary_color": "#red; url(x)"}, format="json")
        self.assertEqual(invalid_color.status_code, 400)
        pending = self.client.post(versions, {"format": "portrait", "primary_color": "#AA3300"}, format="json").data
        self.assertEqual(pending["status"], "draft")
        path = f"{self.path}/template-versions/{pending['id']}"
        self.assertEqual(self.client.post(f"{path}/activate/", {}, format="json").status_code, 409)
        other = Workspace.objects.create(name="Second", slug="second", owner=self.workspace.owner)
        self.assertEqual(
            self.client.post(
                f"/api/workspaces/{other.pk}/template-versions/{pending['id']}/validate/", {}, format="json",
            ).status_code,
            404,
        )
        validated = self.client.post(f"{path}/validate/", {}, format="json").data
        self.assertEqual(validated["status"], "validated")
        self.assertContains(self.client.get(validated["preview_url"]), "Study tip")
        active = self.client.post(f"{path}/activate/", {}, format="json").data
        self.assertEqual(active["status"], "active")
        item = self.client.get(f"{self.path}/items/").data[0]
        generated = self.client.post(f"{self.path}/items/{item['id']}/draft/", {}, format="json").data
        self.assertEqual(generated["template_version_id"], active["id"])
        self.assertContains(self.client.get(generated["preview_url"]), "#AA3300")

    def test_editorial_layout_preview_selection_and_format_validation(self):
        registry = self.client.get(f"{self.path}/templates/").data
        catalog = {item["key"]: item for item in registry["catalog"]}
        layout = catalog["photo-headline"]
        self.assertEqual(layout["category"], "News & Updates")
        self.assertEqual(layout["formats"], ["square", "portrait"])
        preview = self.client.get(layout["preview_url"])
        self.assertEqual(preview["Content-Type"], "image/png")
        self.assertTrue(preview.content.startswith(b"\x89PNG\r\n\x1a\n"))
        quick_setup = f"{self.path}/templates/quick-setup/"
        payload = {"key": "photo-headline", "format": "landscape", "primary_color": "#AA3300"}
        self.assertEqual(self.client.post(quick_setup, payload, format="json").status_code, 400)
        payload["format"] = "portrait"
        template = self.client.post(quick_setup, payload, format="json").data
        version = template["versions"][0]
        fixture = self.client.get(version["preview_url"])
        self.assertContains(fixture, "data:image/jpeg;base64,")
        self.assertContains(fixture, self.workspace.name)
        self.assertIn("img-src data:", fixture["Content-Security-Policy"])
        item = self.client.get(f"{self.path}/items/").data[0]
        draft = self.client.post(f"{self.path}/items/{item['id']}/draft/", {}, format="json").data
        self.assertEqual(draft["template_version_id"], version["id"])
        self.assertNotContains(self.client.get(draft["preview_url"]), "data:image/")

    def test_revisions_keep_previous_preview_and_destinations(self):
        item = self.client.get(f"{self.path}/items/").data[0]
        generated = self.client.post(f"{self.path}/items/{item['id']}/draft/", {}, format="json").data
        path = f"{self.path}/drafts/{generated['id']}"
        prior_preview = self.client.get(generated["preview_url"]).content
        revised = self.client.patch(
            f"{path}/", {"revision": 1, "title": "Updated title", "summary": "Revised summary"}, format="json",
        ).data
        self.assertEqual(revised["revision"], 2)
        self.assertContains(self.client.get(revised["preview_url"]), "Updated title")
        self.assertEqual(self.client.get(generated["preview_url"]).content, prior_preview)
        submitted = self.client.post(
            f"{path}/submit/", {"revision": 2, "destinations": ["facebook"]}, format="json",
        ).data
        self.assertEqual(submitted["revision"], 3)
        history = self.client.get(f"{path}/revisions/").data
        self.assertEqual([snapshot["number"] for snapshot in history], [3, 2, 1])
        self.assertEqual(history[0]["destinations"], ["facebook"])
        self.assertEqual(history[1]["destinations"], ["facebook", "linkedin"])
        self.assertEqual(len({snapshot["checksum"] for snapshot in history}), 3)
        self.assertEqual(
            self.client.post(f"{path}/approve/", {"revision": 2}, format="json").status_code, 409,
        )


    def test_prior_approval_remains_auditable_after_edit(self):
        item = self.client.get(f"{self.path}/items/").data[0]
        draft = self.client.post(f"{self.path}/items/{item['id']}/draft/", {}, format="json").data
        path = f"{self.path}/drafts/{draft['id']}"
        self.assertEqual(self.client.post(f"{path}/submit/", {"revision": 1}, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"{path}/approve/", {"revision": 1}, format="json").status_code, 200)
        edited = self.client.patch(f"{path}/", {"revision": 1, "caption": "New version"}, format="json")
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.data["status"], "draft")
        history = self.client.get(f"{path}/revisions/").data
        self.assertIsNone(history[0]["review_decision"])
        self.assertEqual(history[1]["review_decision"]["outcome"], "approved")
        self.assertEqual(history[1]["review_decision"]["actor_id"], self.workspace.owner_id)
        self.assertEqual(self.client.post(f"{path}/submit/", {"revision": 2}, format="json").status_code, 200)
        changes = self.client.post(
            f"{path}/request-changes/", {"revision": 2, "reason": "Clarify attribution."}, format="json",
        )
        self.assertEqual(changes.status_code, 200)
        second_review = self.client.get(f"{path}/revisions/").data[0]["review_decision"]
        self.assertEqual(second_review["outcome"], "changes_requested")
        self.assertEqual(second_review["note"], "Clarify attribution.")
