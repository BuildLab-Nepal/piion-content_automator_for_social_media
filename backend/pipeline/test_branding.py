"""Project branding and template customization: one resolver for previews, drafts and PNG input."""

import base64
import hashlib
import os
import re
import struct
import zlib
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APITestCase

from .authentication import DEMO_USERNAME
from .branding import resolve_render, sniff_image
from .models import (
    BrandAsset, BrandProfile, ContentBrief, Delivery, Draft, DraftRevision, Source, SourceItem, TemplateCustomization,
    Workspace, WorkspaceMember,
)
from .rendering import CATALOG, catalog_formats


BIIQUIZ = {"name": "biiQuiz", "primary_color": "#282EFE", "website": "biiquiz.example", "email": "hello@biiquiz.example"}
BUILDLAB = {"name": "BuildLab", "primary_color": "#E4572E", "website": "buildlab.example", "phone": "+977 1 555 0100"}


def png_bytes(width=4, height=3, *, metadata_size=0):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    metadata = chunk(b"tEXt", b"Comment\x00" + b"x" * metadata_size) if metadata_size else b""
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + metadata + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    )


def jpeg_bytes(width=16, height=9):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof + b"\xff\xd9"


def webp_bytes(width=20, height=10):
    body = b"WEBP" + b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (
        height - 1
    ).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", len(body)) + body


def fake_png(html, render_format):
    """Stand-in for the isolated browser: a PNG-looking value that identifies its exact HTML input."""
    return b"\x89PNG\r\n\x1a\n" + hashlib.sha256(f"{render_format}:{html}".encode()).digest()


@override_settings(DEMO_MODE=True, RENDER_PNG=False, BACKGROUND_RENDER=False)
class BrandingTests(APITestCase):
    def setUp(self):
        # Pin live publishing off for every test here, whatever the developer's environment says.
        self.enterContext(patch.dict(os.environ, {"SOCIAL_STUDIO_LIVE_PUBLISH": "0"}))
        call_command("seed_demo", stdout=StringIO())
        self.biiquiz = Workspace.objects.get(slug="biiquiz")
        demo = get_user_model().objects.get(username=DEMO_USERNAME)
        self.buildlab = Workspace.objects.create(name="BuildLab", slug="buildlab", owner=demo)
        self.bq = f"/api/workspaces/{self.biiquiz.pk}"
        self.bl = f"/api/workspaces/{self.buildlab.pk}"
        self.assertEqual(self.client.put(f"{self.bq}/brand/", BIIQUIZ, format="json").status_code, 200)
        self.assertEqual(self.client.put(f"{self.bl}/brand/", BUILDLAB, format="json").status_code, 200)

    def upload(self, base, data, *, name="logo.png", content_type="image/png", slot="primary", client=None):
        return (client or self.client).post(
            f"{base}/brand/logos/{slot}/", {"file": SimpleUploadedFile(name, data, content_type=content_type)},
            format="multipart",
        )

    def preview(self, base, key, render_format=None):
        query = f"?format={render_format}" if render_format else ""
        response = self.client.get(f"{base}/templates/catalog/{key}/preview/{query}")
        self.assertEqual(response.status_code, 200, (key, render_format))
        return response.content.decode()

    # Brand settings ---------------------------------------------------------

    def test_brand_defaults_round_trip_and_validation(self):
        other = Workspace.objects.create(name="Fresh", slug="fresh", owner=self.biiquiz.owner)
        fresh = self.client.get(f"/api/workspaces/{other.pk}/brand/").data
        self.assertFalse(fresh["saved"])
        self.assertEqual(fresh["name"], "Fresh")
        self.assertIsNone(fresh["primary_logo_url"])
        self.assertFalse(BrandProfile.objects.filter(workspace=other).exists(), "GET must not write")

        current = self.client.get(f"{self.bq}/brand/").data
        self.assertTrue(current["saved"])
        self.assertEqual(current["email"], BIIQUIZ["email"])
        current["social_handles"]["instagram"] = "@biiquiz.np"
        echoed = self.client.put(f"{self.bq}/brand/", current, format="json")
        self.assertEqual(echoed.status_code, 200, echoed.data)
        self.assertEqual(echoed.data["social_handles"]["instagram"], "biiquiz.np")

        for invalid in (
            {"primary_color": "red"}, {"primary_color": "#12345"}, {"email": "not-an-email"},
            {"website": "javascript:alert(1)"}, {"phone": "call me"}, {"name": ""},
            {"social_handles": {"myspace": "x"}}, {"social_handles": {"x": "bad handle!"}},
            {"font_key": "comic"}, {"unexpected": 1}, {"tagline": "t" * 121},
        ):
            self.assertEqual(self.client.put(f"{self.bq}/brand/", invalid, format="json").status_code, 400, invalid)

    def test_roles_and_cross_workspace_access(self):
        users = get_user_model()
        reviewer = users.objects.create_user("brand-reviewer")
        WorkspaceMember.objects.create(workspace=self.biiquiz, user=reviewer, role="reviewer")
        client = self.client_class()
        client.force_authenticate(reviewer)
        self.assertEqual(client.get(f"{self.bq}/brand/").status_code, 200)
        self.assertEqual(client.put(f"{self.bq}/brand/", {"name": "Taken"}, format="json").status_code, 403)
        self.assertEqual(self.upload(self.bq, png_bytes(), client=client).status_code, 403)
        self.assertEqual(client.put(
            f"{self.bq}/templates/catalog/news-card/customization/", {"overrides": {}}, format="json",
        ).status_code, 403)

        stranger_space = Workspace.objects.create(name="Elsewhere", slug="elsewhere", owner=reviewer)
        base = f"/api/workspaces/{stranger_space.pk}"
        for method, url in (
            ("get", f"{base}/brand/"), ("put", f"{base}/brand/"), ("get", f"{base}/brand/logos/primary/"),
            ("get", f"{base}/templates/catalog/"), ("get", f"{base}/templates/catalog/news-card/preview/"),
            ("get", f"{base}/templates/catalog/news-card/customization/"),
            ("put", f"{base}/templates/catalog/news-card/customization/"),
        ):
            self.assertEqual(getattr(self.client, method)(url, {}, format="json").status_code, 404, url)

    # Logos ------------------------------------------------------------------

    def test_logo_upload_validation(self):
        self.assertEqual(sniff_image(png_bytes(4, 3)), ("png", 4, 3))
        self.assertEqual(sniff_image(jpeg_bytes(16, 9)), ("jpeg", 16, 9))
        self.assertEqual(sniff_image(webp_bytes(20, 10)), ("webp", 20, 10))
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(1)</script></svg>'
        rejected = [
            (svg, "logo.svg", "image/svg+xml"),
            (svg, "logo.png", "image/png"),  # spoofed content type
            (b"GIF89a" + b"\x00" * 20, "logo.gif", "image/gif"),
            (b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, "logo.png", "image/png"),  # wrong structure
            (png_bytes(2001, 1), "wide.png", "image/png"),
            (b"<html><script>alert(1)</script></html>", "logo.jpg", "image/jpeg"),
        ]
        for data, name, content_type in rejected:
            self.assertEqual(self.upload(self.bq, data, name=name, content_type=content_type).status_code, 400, name)
        self.assertIsNone(self.client.get(f"{self.bq}/brand/").data["primary_logo_url"])

        for data, mime in ((png_bytes(), "image/png"), (jpeg_bytes(), "image/jpeg"), (webp_bytes(), "image/webp")):
            response = self.upload(self.bq, data, name="x.bin", content_type="application/octet-stream")
            self.assertEqual(response.status_code, 200, response.data)
            served = self.client.get(response.data["primary_logo_url"])
            self.assertEqual(served["Content-Type"], mime)
            self.assertEqual(served["X-Content-Type-Options"], "nosniff")
            self.assertIn("private", served["Cache-Control"])
            self.assertEqual(served.content, data)
        self.assertEqual(self.upload(self.bq, png_bytes(), slot="third").status_code, 404)
        deleted = self.client.delete(f"{self.bq}/brand/logos/primary/")
        self.assertIsNone(deleted.data["primary_logo_url"])
        self.assertEqual(self.client.get(f"{self.bq}/brand/logos/primary/").status_code, 404)

    def test_both_large_logo_uploads_are_available_in_the_template_preview(self):
        primary = png_bytes(metadata_size=1536 * 1024)
        secondary = png_bytes(width=6, metadata_size=512 * 1024)
        for slot, data in (("primary", primary), ("secondary", secondary)):
            response = self.upload(self.bq, data, slot=slot)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(self.client.get(response.data[f"{slot}_logo_url"]).content, data)

        preview = self.preview(self.bq, "story-announcement")
        for data in (primary, secondary):
            encoded = base64.b64encode(data).decode("ascii")
            self.assertIn(f'src="data:image/png;base64,{encoded}"', preview)

    def test_logo_changes_preview_html_and_png_input(self):
        before = self.preview(self.bq, "news-card")
        self.assertNotIn("data:image/png;base64", before)
        logo = png_bytes(8, 8)
        self.assertEqual(self.upload(self.bq, logo).status_code, 200)
        html, config = resolve_render(self.biiquiz, "breaking-news")
        self.assertEqual(config["brand"]["logo_sha256"], hashlib.sha256(logo).hexdigest())
        self.assertNotIn("logo_url", config["brand"])
        if "{{ logo }}" in open_source("breaking-news") or "brand.logo_url" in open_source("breaking-news"):
            self.assertIn("data:image/png;base64,", html)
        hidden, _ = resolve_render(self.biiquiz, "breaking-news", overrides={"settings.show_logo": False})
        self.assertNotIn("data:image/png;base64,", hidden)

        with override_settings(RENDER_PNG=True), patch("pipeline.template_api.capture_png", side_effect=fake_png) as capture:
            first = self.client.get(f"{self.bq}/templates/catalog/breaking-news/image/")
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first["Content-Type"], "image/png")
            self.client.get(f"{self.bq}/templates/catalog/breaking-news/image/")
            self.assertEqual(capture.call_count, 1, "identical resolved HTML is served from the cache")
            self.client.delete(f"{self.bq}/brand/logos/primary/")
            second = self.client.get(f"{self.bq}/templates/catalog/breaking-news/image/")
        self.assertEqual(capture.call_count, 2)
        self.assertNotEqual(first.content, second.content)
        self.assertEqual(self.client.get(f"{self.bq}/templates/catalog/breaking-news/image/").status_code, 404)

    # Catalog previews -------------------------------------------------------

    def test_every_catalog_preview_uses_the_active_workspace_brand(self):
        catalog = self.client.get(f"{self.bq}/templates/catalog/").data
        self.assertEqual([entry["key"] for entry in catalog], list(CATALOG))
        self.assertEqual(len(catalog), 80)
        for entry in catalog:
            self.assertTrue(entry["editable_properties"], entry["key"])
            self.assertIn(entry["default_format"], entry["formats"])
            self.assertIsNone(entry["customization"])
        response = self.client.get(f"{self.bq}/templates/catalog/news-card/preview/")
        self.assertIn("default-src 'none'", response["Content-Security-Policy"])
        self.assertIn("img-src data:", response["Content-Security-Policy"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

        for key in CATALOG:
            for render_format in catalog_formats(key):
                for base, own, other in ((self.bq, BIIQUIZ, BUILDLAB), (self.bl, BUILDLAB, BIIQUIZ)):
                    html = self.preview(base, key, render_format)
                    if references(key, "brand_name", "brand.name"):
                        self.assertIn(own["name"], html, key)
                    if references(key, "primary_color", "brand.primary_color"):
                        self.assertIn(own["primary_color"].lower(), html.lower(), key)
                    self.assertNotIn(other["name"], html, (key, render_format))
                    self.assertNotIn(other["primary_color"].lower(), html.lower(), (key, render_format))
                    self.assertNotIn(other["website"], html, (key, render_format))
                    self.assertNotIn("Field Journal", html, key)
                    self.assertIsNone(EMPTY_CONTACT.search(html), (key, render_format))
        self.assertEqual(self.client.get(f"{self.bq}/templates/catalog/news-card/preview/?format=story").status_code, 400)
        self.assertEqual(self.client.get(f"{self.bq}/templates/catalog/missing-card/preview/").status_code, 404)

    def test_brand_text_is_escaped(self):
        hostile = '<script>alert(1)</script><img src=x onerror=alert(2)>'
        self.assertEqual(self.client.put(f"{self.bq}/brand/", {"name": hostile, "tagline": hostile}, format="json").status_code, 200)
        for key in ("news-card", "breaking-news"):
            html = self.preview(self.bq, key)
            self.assertNotIn("<script>", html)
            self.assertNotIn("onerror=alert", html.replace("&#34;", '"').split("&lt;img")[0])
        html, _ = resolve_render(self.biiquiz, "news-card", source_html=CONTRACT_CARD)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        unsaved = self.client.post(
            f"{self.bq}/templates/catalog/news-card/preview/",
            {"overrides": {"content.headline": "<script>x()</script>"}}, format="json",
        )
        self.assertEqual(unsaved.status_code, 200)
        self.assertNotIn("<script>", unsaved.content.decode())

    def test_contact_fields_appear_and_disappear_without_empty_wrappers(self):
        html, _ = resolve_render(self.biiquiz, "news-card", source_html=CONTRACT_CARD)
        self.assertIn(BIIQUIZ["website"], html)
        self.assertIn(BIIQUIZ["email"], html)
        self.assertNotIn('class="phone"', html)
        self.assertIsNone(EMPTY_CONTACT.search(html))

        self.client.put(f"{self.bq}/brand/", {"email": "", "phone": "+977 98 0000 0000"}, format="json")
        html, _ = resolve_render(self.biiquiz, "news-card", source_html=CONTRACT_CARD)
        self.assertNotIn('class="email"', html)
        self.assertIn('class="phone"', html)

        html, config = resolve_render(self.biiquiz, "news-card", source_html=CONTRACT_CARD,
                                      overrides={"settings.show_contact": False})
        self.assertNotIn("<footer", html)
        self.assertEqual(config["brand"]["website"], "")
        self.client.put(f"{self.bq}/brand/", {"website": "", "phone": ""}, format="json")
        html, _ = resolve_render(self.biiquiz, "news-card", source_html=CONTRACT_CARD)
        self.assertNotIn("<footer", html)

        # Shipped templates: the website follows the brand and vanishes when cleared.
        self.client.put(f"{self.bq}/brand/", {"website": "contact.biiquiz.example"}, format="json")
        users_website = [key for key in CATALOG if references(key, "website", "brand.website")]
        for key in users_website:
            self.assertIn("contact.biiquiz.example", self.preview(self.bq, key), key)
        self.client.put(f"{self.bq}/brand/", {"website": ""}, format="json")
        for key in users_website:
            html = self.preview(self.bq, key)
            self.assertNotIn("contact.biiquiz.example", html)
            self.assertNotIn("example.org", html, "sample website must not leak into a branded preview")
            self.assertIsNone(EMPTY_CONTACT.search(html), key)

    # Customization ----------------------------------------------------------

    def test_customization_persists_resets_and_is_isolated(self):
        url = "templates/catalog/news-card/customization/"
        self.assertIsNone(self.client.get(f"{self.bq}/{url}").data["overrides"])
        saved = self.client.put(f"{self.bq}/{url}", {"overrides": {
            "settings.logo_position": "center", "settings.show_footer": False, "brand.primary_color": "#00aa55",
        }}, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["overrides"]["brand.primary_color"], "#00AA55")
        # Persisted: a fresh read (as after a page refresh) returns the same values.
        self.assertEqual(self.client.get(f"{self.bq}/{url}").data["overrides"], saved.data["overrides"])
        catalog = {entry["key"]: entry for entry in self.client.get(f"{self.bq}/templates/catalog/").data}
        self.assertEqual(catalog["news-card"]["customization"], saved.data["overrides"])
        self.assertIn("#00AA55", self.preview(self.bq, "news-card"))
        _, config = resolve_render(self.biiquiz, "news-card")
        self.assertEqual(config["settings"]["logo_position"], "center")
        self.assertFalse(config["settings"]["show_footer"])

        self.assertIsNone(self.client.get(f"{self.bl}/{url}").data["overrides"])
        self.assertNotIn("#00AA55", self.preview(self.bl, "news-card"))
        self.assertIn(BUILDLAB["primary_color"], self.preview(self.bl, "news-card"))
        self.assertFalse(TemplateCustomization.objects.filter(workspace=self.buildlab).exists())

        for invalid in (
            {"settings.unknown": True}, {"settings.show_logo": "yes"}, {"settings.logo_position": "top"},
            {"brand.primary_color": "blue"}, {"brand.logo_url": "data:image/png;base64,AAAA"},
            {"content.headline": "Stored content"}, {"settings.format": "story"}, {"brand.font_key": "comic"},
        ):
            response = self.client.put(f"{self.bq}/{url}", {"overrides": invalid}, format="json")
            self.assertEqual(response.status_code, 400, invalid)
        self.assertEqual(self.client.put(f"{self.bq}/{url}", {"overrides": {}, "extra": 1}, format="json").status_code, 400)
        self.assertEqual(self.client.get(f"{self.bq}/{url}").data["overrides"], saved.data["overrides"])

        unsaved = self.client.post(f"{self.bq}/templates/catalog/news-card/preview/", {
            "overrides": {"brand.primary_color": "#123456"}, "format": "landscape",
        }, format="json")
        self.assertEqual(unsaved.status_code, 200)
        self.assertIn("#123456", unsaved.content.decode())
        self.assertEqual(self.client.get(f"{self.bq}/{url}").data["overrides"], saved.data["overrides"], "preview never saves")

        reset = self.client.delete(f"{self.bq}/{url}")
        self.assertIsNone(reset.data["overrides"])
        self.assertFalse(TemplateCustomization.objects.filter(workspace=self.biiquiz).exists())
        self.assertIn(BIIQUIZ["primary_color"], self.preview(self.bq, "news-card"))

    # Drafts and snapshots ---------------------------------------------------

    def make_draft(self, base, workspace, *, brief_template=None):
        item = SourceItem.objects.filter(source__workspace=workspace, draft__isnull=True).first()
        if item is None:
            source = Source.objects.create(workspace=workspace, kind="rss", title="Fixture feed", status="active")
            item = SourceItem.objects.create(source=source, origin_key="fixture-1", title="Fixture", summary="Fixture summary")
        if brief_template:
            ContentBrief.objects.create(
                item=item, angle="a", key_points=["k"], headline="Brief headline", summary="Brief summary",
                caption="c", template_key=brief_template,
            )
        with patch("pipeline.revisions.capture_png", side_effect=fake_png):
            response = self.client.post(f"{base}/items/{item.pk}/draft/", {}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def approve(self, base, draft, schedule=False):
        path = f"{base}/drafts/{draft['id']}"
        form = {"revision": draft["revision"], "destinations": ["facebook"], "scheduled_at": "2099-01-01T00:00:00Z"}
        submitted = self.client.post(f"{path}/submit/", form, format="json").data
        form["revision"] = submitted["revision"]
        self.assertEqual(self.client.post(f"{path}/approve/", form, format="json").status_code, 200)
        if schedule:
            self.assertEqual(self.client.post(f"{path}/schedule/", form, format="json").status_code, 201)
        return submitted["revision"]

    def test_approved_and_scheduled_revisions_are_never_rerendered(self):
        self.enterContext(patch("pipeline.publisher.publish_due", side_effect=AssertionError("no publishing in tests")))
        approved = self.make_draft(self.bq, self.biiquiz)
        approved_revision = self.approve(self.bq, approved)
        scheduled = self.make_draft(self.bq, self.biiquiz)
        scheduled_revision = self.approve(self.bq, scheduled, schedule=True)
        self.assertEqual(Delivery.objects.filter(draft_id=scheduled["id"], status="scheduled").count(), 1)
        frozen = {
            row.pk: (row.preview_html, bytes(row.preview_png), row.checksum, row.render_config)
            for row in DraftRevision.objects.filter(draft_id__in=[approved["id"], scheduled["id"]])
        }
        snapshot = DraftRevision.objects.get(draft_id=approved["id"], number=approved_revision)
        self.assertEqual(snapshot.render_config["brand"]["name"], "biiQuiz")
        self.assertIn("biiQuiz", snapshot.preview_html)

        self.client.put(f"{self.bq}/brand/", {"name": "biiQuiz Renamed", "primary_color": "#000000"}, format="json")
        self.upload(self.bq, png_bytes())
        self.client.put(f"{self.bq}/templates/catalog/news-card/customization/",
                        {"overrides": {"settings.show_footer": False}}, format="json")

        for row in DraftRevision.objects.filter(pk__in=frozen):
            self.assertEqual((row.preview_html, bytes(row.preview_png), row.checksum, row.render_config), frozen[row.pk])
        for draft, revision in ((approved, approved_revision), (scheduled, scheduled_revision)):
            served = self.client.get(f"{self.bq}/drafts/{draft['id']}/revisions/{revision}/preview/")
            self.assertNotIn("biiQuiz Renamed", served.content.decode())
            self.assertIn("img-src data:", served["Content-Security-Policy"])
        self.assertEqual(Draft.objects.get(pk=scheduled["id"]).status, "scheduled")

        # A new revision of an editable draft picks up the new brand and records its config.
        editable = self.make_draft(self.bq, self.biiquiz)
        with patch("pipeline.revisions.capture_png", side_effect=fake_png):
            edited = self.client.patch(f"{self.bq}/drafts/{editable['id']}/", {
                "revision": editable["revision"], "title": "Edited title",
            }, format="json")
        self.assertEqual(edited.status_code, 200, edited.data)
        latest = DraftRevision.objects.get(draft_id=editable["id"], number=edited.data["revision"])
        self.assertIn("biiQuiz Renamed", latest.preview_html)
        self.assertEqual(latest.render_config["brand"]["name"], "biiQuiz Renamed")
        self.assertEqual(latest.render_config["brand"]["logo_sha256"], hashlib.sha256(png_bytes()).hexdigest())
        self.assertFalse(latest.render_config["settings"]["show_footer"])
        self.assertEqual(bytes(latest.preview_png), fake_png(latest.preview_html, latest.render_config["format"]))

    def test_drafts_render_brief_template_with_workspace_brand(self):
        draft = self.make_draft(self.bl, self.buildlab, brief_template="breaking-news")
        snapshot = DraftRevision.objects.get(draft_id=draft["id"], number=draft["revision"])
        self.assertEqual(snapshot.render_config["template_key"], "breaking-news")
        self.assertIn("BuildLab", snapshot.preview_html)
        self.assertNotIn("biiQuiz", snapshot.preview_html)
        self.assertIn("Brief headline", snapshot.preview_html)
        self.assertIsNone(draft["template_version_id"])

    # Agents -----------------------------------------------------------------

    def test_brief_cannot_change_branding(self):
        brand_before = list(BrandProfile.objects.values())
        item = SourceItem.objects.filter(source__workspace=self.biiquiz).first()
        brief = {
            "angle": "a", "key_points": ["k"], "headline": "h", "summary": "s", "caption": "c",
            "template_key": "breaking-news",
        }
        url = f"{self.bq}/items/{item.pk}/brief/"
        for extra in ({"brand": {"name": "Hijack"}}, {"primary_color": "#000000"}, {"customization": {}}):
            self.assertEqual(self.client.put(url, {**brief, **extra}, format="json").status_code, 400, extra)
        self.assertEqual(self.client.put(url, brief, format="json").status_code, 200)

        with patch.dict(os.environ, {"SOCIAL_STUDIO_DB": "test"}), self.assertRaises(CommandError):
            call_command("save_brief", "--workspace", "biiquiz", "--item", str(item.pk),
                         stdin=StringIO('{"angle":"a","key_points":["k"],"headline":"h","summary":"s",'
                                        '"caption":"c","brand":{"name":"Hijack"}}'),
                         stdout=StringIO(), stderr=StringIO())
        with patch.dict(os.environ, {"SOCIAL_STUDIO_DB": "test"}):
            out = StringIO()
            call_command("brief_queue", "--workspace", "biiquiz", "--all", stdout=out)
        import json

        queue = json.loads(out.getvalue())
        self.assertEqual(queue["brand"]["name"], "biiQuiz")
        self.assertNotIn("logo", json.dumps(queue["brand"]).replace("has_logo", ""))
        self.assertEqual(len(queue["templates"]), 80)
        self.assertTrue({"key", "name", "category", "description", "formats", "customized"} <= set(queue["templates"][0]))
        self.assertEqual(list(BrandProfile.objects.values()), brand_before)
        self.assertFalse(TemplateCustomization.objects.exists())


    # Image library ----------------------------------------------------------

    def upload_asset(self, base, data, *, name="photo.jpg", content_type="image/jpeg"):
        return self.client.post(
            f"{base}/brand/assets/", {"file": SimpleUploadedFile(name, data, content_type=content_type)}, format="multipart",
        )

    def test_image_library_is_permanent_scoped_and_used_by_layouts_and_drafts(self):
        from .rendering import EDITORIAL

        key = next(key for key, entry in EDITORIAL.items() if "featured_image" in entry["fields"])
        url = f"templates/catalog/{key}/customization/"
        props = {prop["key"]: prop for prop in self.client.get(f"{self.bq}/{url}").data["editable_properties"]}
        self.assertEqual(props["settings.featured_asset"]["type"], "image")
        self.assertNotIn("settings.featured_asset", {
            prop["key"] for prop in self.client.get(f"{self.bq}/templates/catalog/news-card/customization/").data["editable_properties"]
        })

        photo = jpeg_bytes(1200, 800)
        created = self.upload_asset(self.bq, photo, name="campus.jpg")
        self.assertEqual(created.status_code, 201, created.data)
        asset_id = created.data["id"]
        self.assertEqual((created.data["width"], created.data["height"], created.data["name"]), (1200, 800, "campus.jpg"))
        listing = self.client.get(f"{self.bq}/brand/assets/").data["assets"]
        self.assertEqual([asset["id"] for asset in listing], [asset_id])
        self.assertEqual(self.client.get(f"{self.bl}/brand/assets/").data["assets"], [], "libraries are per project")
        fetched = self.client.get(created.data["url"])
        self.assertEqual((fetched.status_code, fetched["Content-Type"], fetched["X-Content-Type-Options"]), (200, "image/jpeg", "nosniff"))
        self.assertEqual(self.client.get(f"{self.bl}/brand/assets/{asset_id}/").status_code, 404)

        for data, name, kind in (
            (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "x.svg", "image/svg+xml"),
            (b"GIF89a....", "x.gif", "image/gif"),
            (b"\xff\xd8" + b"\x00" * (1024 * 1024), "big.jpg", "image/jpeg"),
            (jpeg_bytes(5000, 10), "wide.jpg", "image/jpeg"),
        ):
            self.assertEqual(self.upload_asset(self.bq, data, name=name, content_type=kind).status_code, 400, name)
        self.assertEqual(BrandAsset.objects.count(), 1)

        # Other projects can neither save nor preview with this project's image.
        self.assertEqual(self.client.put(f"{self.bl}/{url}", {"overrides": {"settings.featured_asset": asset_id}}, format="json").status_code, 400)
        encoded = base64.b64encode(photo).decode()
        leaked = self.client.post(f"{self.bl}/templates/catalog/{key}/preview/", {"overrides": {"settings.featured_asset": asset_id}}, format="json")
        self.assertNotIn(encoded, leaked.content.decode())
        for invalid in ("1", True, 0, -3):
            self.assertEqual(self.client.put(f"{self.bq}/{url}", {"overrides": {"settings.featured_asset": invalid}}, format="json").status_code, 400)

        saved = self.client.put(f"{self.bq}/{url}", {"overrides": {"settings.featured_asset": asset_id}}, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertIn(encoded, self.preview(self.bq, key))
        self.assertNotIn(encoded, self.preview(self.bl, key))
        dropped = self.client.post(f"{self.bq}/templates/catalog/{key}/preview/", {"overrides": {"settings.featured_asset": None}}, format="json")
        self.assertNotIn(encoded, dropped.content.decode(), "null previews without the saved value")
        self.assertIn(encoded, self.preview(self.bq, key), "and stores nothing")
        _, config = resolve_render(self.biiquiz, key)
        self.assertEqual(config["images_sha256"], {"featured_asset": hashlib.sha256(photo).hexdigest()})

        draft = self.make_draft(self.bq, self.biiquiz, brief_template=key)
        revision = DraftRevision.objects.get(pk=draft["revision"])
        self.assertIn(encoded, revision.preview_html, "drafts use the saved image")
        frozen = (revision.preview_html, revision.checksum)

        self.assertEqual(self.client.delete(f"{self.bq}/brand/assets/{asset_id}/").status_code, 204)
        self.assertEqual(self.client.delete(f"{self.bq}/brand/assets/{asset_id}/").status_code, 404)
        self.assertNotIn("settings.featured_asset", self.client.get(f"{self.bq}/{url}").data["overrides"])
        self.assertNotIn(encoded, self.preview(self.bq, key))
        revision.refresh_from_db()
        self.assertEqual((revision.preview_html, revision.checksum), frozen, "rendered drafts keep their copy")

CONTRACT_CARD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{{ content.headline }}</title>
<style>.card{color:{{ brand.text_color }};background:{{ brand.background_color }};--brand:{{ brand.primary_color }};font-family:{{ brand.font_stack }}}</style>
</head><body><article class="card">
<header class="brand-header">{% if brand.logo_url and settings.show_logo %}<img src="{{ brand.logo_url }}" alt="" class="brand-logo">{% endif %}<span>{{ brand.name }}</span>{% if brand.tagline %}<small>{{ brand.tagline }}</small>{% endif %}</header>
<main><h1>{{ content.headline }}</h1><p>{{ content.description }}</p></main>
{% if settings.show_footer and (brand.website or brand.phone or brand.email) %}<footer class="contact">{% if brand.website %}<span class="website">{{ brand.website }}</span>{% endif %}{% if brand.phone %}<span class="phone">{{ brand.phone }}</span>{% endif %}{% if brand.email %}<span class="email">{{ brand.email }}</span>{% endif %}</footer>{% endif %}
</article></body></html>"""

# An element whose class names a contact field but that renders with no content.
EMPTY_CONTACT = re.compile(
    r'<(?:span|div|p|small|footer|address|li|strong)\b[^>]*class="[^"]*\b(?:contact|website|phone|email|address|handles?)\b[^"]*"[^>]*>\s*</',
)


def open_source(key):
    from .rendering import catalog_source

    return catalog_source(key)


def references(key, *names):
    source = open_source(key)
    return any(re.search(r"{{-?\s*" + re.escape(name) + r"\b", source) for name in names)
