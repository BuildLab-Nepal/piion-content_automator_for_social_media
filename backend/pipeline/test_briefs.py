import json
import os
import tempfile
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import ContentBrief, Draft, FacebookPage, SocialDestination, Workspace, WorkspaceMember


PNG_FIXTURE = b"\x89PNG\r\n\x1a\nfixture"


def brief_payload(**overrides):
    payload = {
        "angle": "Why short daily quizzes help retention",
        "key_points": ["Spaced practice beats cramming", "Five minutes a day is enough"],
        "headline": "Five minutes a day keeps forgetting away",
        "summary": "A short daily quiz habit improves recall for students.",
        "caption": "Short daily practice builds lasting memory.",
        "platform_captions": {"x": "Daily quizzes beat cramming.", "linkedin": "Spaced practice works."},
        "hashtags": ["Learning", "#study_tips"],
        "template_key": "tip-card",
    }
    payload.update(overrides)
    return payload


@override_settings(DEMO_MODE=True, RENDER_PNG=False, BACKGROUND_RENDER=False)
class ContentBriefTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")
        self.path = f"/api/workspaces/{self.workspace.pk}"
        self.item = self.client.get(f"{self.path}/items/").data[0]
        self.brief_path = f"{self.path}/items/{self.item['id']}/brief/"

    def member_client(self, role):
        user = get_user_model().objects.create_user(f"brief-{role}")
        WorkspaceMember.objects.create(workspace=self.workspace, user=user, role=role)
        client = self.client_class()
        client.force_authenticate(user)
        return client

    def put_brief(self, **overrides):
        return self.client.put(self.brief_path, brief_payload(**overrides), format="json")

    def quick_setup(self, key="tip-card", **body):
        with patch("pipeline.template_api.capture_png", return_value=PNG_FIXTURE):
            return self.client.post(f"{self.path}/templates/quick-setup/", {"key": key, **body}, format="json")

    def test_validation_limits_and_hashtag_normalisation(self):
        self.assertEqual(self.put_brief(unexpected="x").status_code, 400)
        self.assertEqual(self.put_brief(headline="h" * 131).status_code, 400)
        self.assertEqual(self.put_brief(key_points=[]).status_code, 400)
        self.assertEqual(self.put_brief(key_points=["p"] * 7).status_code, 400)
        self.assertEqual(self.put_brief(hashtags=[f"tag{n}" for n in range(11)]).status_code, 400)
        self.assertEqual(self.put_brief(hashtags=["no spaces"]).status_code, 400)
        self.assertEqual(self.put_brief(template_key="unknown-card").status_code, 400)
        self.assertEqual(self.put_brief(platform_captions={"x": "x" * 281}).status_code, 400)
        self.assertEqual(self.put_brief(platform_captions={"instagram": "i" * 2201}).status_code, 400)
        self.assertEqual(self.put_brief(platform_captions={"myspace": "hi"}).status_code, 400)
        missing = brief_payload()
        missing.pop("angle")
        self.assertEqual(self.client.put(self.brief_path, missing, format="json").status_code, 400)
        self.assertFalse(ContentBrief.objects.exists())

        saved = self.put_brief(platform_captions={"x": "x" * 280}, hashtags=["#Learning", "learning", "Study_2"])
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["hashtags"], ["#Learning", "#Study_2"])
        self.assertEqual(saved.data["prepared_by"], "editor")
        self.assertIn("updated_at", saved.data)
        # A GET result can be sent back unchanged.
        echoed = self.client.put(self.brief_path, self.client.get(self.brief_path).data, format="json")
        self.assertEqual(echoed.status_code, 200, echoed.data)
        self.assertEqual(ContentBrief.objects.count(), 1)

    def test_roles_and_workspace_boundary(self):
        reviewer = self.member_client("reviewer")
        self.assertEqual(reviewer.put(self.brief_path, brief_payload(), format="json").status_code, 403)
        editor = self.member_client("editor")
        self.assertEqual(editor.put(self.brief_path, brief_payload(), format="json").status_code, 200)
        self.assertEqual(reviewer.get(self.brief_path).status_code, 200)
        self.assertEqual(reviewer.post(f"{self.brief_path}apply/", {}, format="json").status_code, 403)

        other = Workspace.objects.create(name="Second", slug="second", owner=self.workspace.owner)
        foreign = f"/api/workspaces/{other.pk}/items/{self.item['id']}/brief/"
        self.assertEqual(self.client.get(foreign).status_code, 404)
        self.assertEqual(self.client.put(foreign, brief_payload(), format="json").status_code, 404)
        self.assertEqual(self.client.post(f"{foreign}apply/", {}, format="json").status_code, 404)

    def test_item_stages(self):
        def stage():
            items = self.client.get(f"{self.path}/items/").data
            return next(item for item in items if item["id"] == self.item["id"])

        self.assertEqual((stage()["stage"], stage()["brief"]), ("needs_brief", None))
        self.put_brief()
        current = stage()
        self.assertEqual(current["stage"], "brief_ready")
        self.assertEqual(current["brief"]["headline"], brief_payload()["headline"])
        draft = self.client.post(f"{self.path}/items/{self.item['id']}/draft/", {}, format="json").data
        self.assertEqual(stage()["stage"], "draft")
        self.client.post(f"{self.path}/drafts/{draft['id']}/submit/", {"revision": 1}, format="json")
        self.assertEqual(stage()["stage"], "in_review")

    def test_generate_draft_from_brief_and_template_key(self):
        setup = self.quick_setup("tip-card", primary_color="#AA3300")
        self.assertEqual(setup.status_code, 201, setup.data)
        self.put_brief()
        generated = self.client.post(f"{self.path}/items/{self.item['id']}/draft/", {}, format="json")
        self.assertEqual(generated.status_code, 201)
        draft = generated.data
        self.assertEqual(draft["title"], brief_payload()["headline"])
        self.assertEqual(draft["summary"], brief_payload()["summary"])
        self.assertEqual(draft["caption"], "Short daily practice builds lasting memory.\n\n#Learning #study_tips")
        self.assertEqual(draft["template_version_id"], setup.data["active_version_id"])
        self.assertContains(self.client.get(draft["preview_url"]), "#AA3300")

    def test_brief_without_workspace_template_uses_default_and_no_brief_keeps_old_caption(self):
        self.put_brief(template_key="insight-card", hashtags=[])
        draft = self.client.post(f"{self.path}/items/{self.item['id']}/draft/", {}, format="json").data
        self.assertIsNone(draft["template_version_id"])
        self.assertEqual(draft["caption"], brief_payload()["caption"])
        plain = self.client.get(f"{self.path}/items/").data[1]
        plain_draft = self.client.post(f"{self.path}/items/{plain['id']}/draft/", {}, format="json").data
        self.assertEqual(plain_draft["title"], plain["title"])
        self.assertTrue(plain_draft["caption"].startswith(f"{plain['title']}\n\n{plain['summary']}\n\nSource: "))

    def test_apply_creates_then_revises_and_conflicts_in_review(self):
        apply_path = f"{self.brief_path}apply/"
        self.assertEqual(self.client.post(apply_path, {}, format="json").status_code, 409)
        self.put_brief()
        created = self.client.post(apply_path, {}, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["revision"], 1)
        draft_path = f"{self.path}/drafts/{created.data['id']}"
        self.assertEqual(self.client.post(f"{draft_path}/submit/", {"revision": 1}, format="json").status_code, 200)
        self.client.post(f"{draft_path}/request-changes/", {"revision": 1, "reason": "Sharper"}, format="json")

        self.put_brief(headline="A sharper headline")
        revised = self.client.post(apply_path, {}, format="json")
        self.assertEqual(revised.status_code, 200)
        self.assertEqual(revised.data["revision"], 2)
        self.assertEqual(revised.data["status"], "draft")
        self.assertEqual(revised.data["title"], "A sharper headline")
        history = self.client.get(f"{draft_path}/revisions/").data
        self.assertEqual([snapshot["number"] for snapshot in history], [2, 1])
        unchanged = self.client.post(apply_path, {}, format="json")
        self.assertEqual(unchanged.data["revision"], 2)

        self.client.post(f"{draft_path}/submit/", {"revision": 2}, format="json")
        self.put_brief(headline="Too late")
        self.assertEqual(self.client.post(apply_path, {}, format="json").status_code, 409)
        self.assertEqual(Draft.objects.get().title, "A sharper headline")

    def test_quick_setup_creates_active_validated_version(self):
        self.assertEqual(self.quick_setup("untrusted").status_code, 400)
        self.assertEqual(self.quick_setup("news-card", html="<script>").status_code, 400)
        first = self.quick_setup("news-card")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data["key"], "news-card")
        active = first.data["versions"][0]
        self.assertEqual(active["status"], "active")
        self.assertEqual(active["format"], "square")
        self.assertEqual(active["primary_color"], "#282EFE")
        self.assertEqual(first.data["active_version_id"], active["id"])
        self.assertEqual(self.client.get(active["image_url"])["Content-Type"], "image/png")
        second = self.quick_setup("news-card", format="portrait", primary_color="#112233")
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertEqual([v["status"] for v in second.data["versions"]], ["active", "validated"])
        registry = self.client.get(f"{self.path}/templates/").data["templates"]
        self.assertEqual(registry, [second.data])
        reviewer = self.member_client("reviewer")
        denied = reviewer.post(f"{self.path}/templates/quick-setup/", {"key": "tip-card"}, format="json")
        self.assertEqual(denied.status_code, 403)

    def test_pipeline_counts_and_platform_accounts(self):
        self.put_brief()
        FacebookPage.objects.create(workspace=self.workspace, account_ref="ca_x", page_id="1", page_name="biiQuiz Page")
        SocialDestination.objects.create(
            workspace=self.workspace, platform="instagram", account_ref="ca_y", profile_name="biiquiz.ig",
        )
        SocialDestination.objects.create(workspace=self.workspace, platform="tiktok", pending_account_ref="ca_z")
        total = len(self.client.get(f"{self.path}/items/").data)
        other = self.client.get(f"{self.path}/items/").data[1]
        self.client.post(f"{self.path}/items/{other['id']}/draft/", {}, format="json")

        owner_view = self.client.get(f"{self.path}/pipeline/").data
        counts = owner_view["counts"]
        self.assertEqual(set(counts), {
            "needs_brief", "brief_ready", "draft", "in_review", "changes_requested", "approved", "scheduled",
        })
        self.assertEqual((counts["brief_ready"], counts["draft"], counts["needs_brief"]), (1, 1, total - 2))
        platforms = {row["id"]: row for row in owner_view["platforms"]}
        self.assertEqual(list(platforms), ["facebook", "linkedin", "instagram", "tiktok"])
        self.assertEqual({key: platforms["facebook"][key] for key in ("id", "name", "connected", "account")}, {
            "id": "facebook", "name": "Facebook", "connected": True, "account": "biiQuiz Page",
        })
        self.assertIn("ready", platforms["facebook"])
        self.assertIs(owner_view["live_publishing"], False)
        self.assertEqual(platforms["instagram"]["account"], "biiquiz.ig")
        self.assertFalse(platforms["tiktok"]["connected"])
        self.assertFalse(platforms["linkedin"]["connected"])

        editor_view = self.member_client("editor").get(f"{self.path}/pipeline/").data
        self.assertTrue(all(row["account"] is None for row in editor_view["platforms"]))
        self.assertTrue(editor_view["platforms"][0]["connected"])
        stranger = Workspace.objects.create(name="Other", slug="other", owner=get_user_model().objects.create(username="o"))
        self.assertEqual(self.client.get(f"/api/workspaces/{stranger.pk}/pipeline/").status_code, 404)


@override_settings(DEMO_MODE=True, RENDER_PNG=False, BACKGROUND_RENDER=False)
class BriefCommandTests(APITestCase):
    def setUp(self):
        call_command("seed_demo", stdout=StringIO())
        self.workspace = Workspace.objects.get(slug="biiquiz")
        self.enterContext(patch.dict(os.environ, {"SOCIAL_STUDIO_DB": "test-database"}))

    def queue(self, *args):
        out = StringIO()
        call_command("brief_queue", "--workspace", "biiquiz", *args, stdout=out)
        return json.loads(out.getvalue())

    def save(self, payload, *args, stdin=True):
        out, err = StringIO(), StringIO()
        options = {"stdout": out, "stderr": err}
        if stdin:
            options["stdin"] = StringIO(json.dumps(payload))
        call_command("save_brief", "--workspace", "biiquiz", *args, **options)
        return json.loads(out.getvalue())

    def test_queue_lists_items_without_briefs(self):
        queue = self.queue()
        self.assertEqual(queue["workspace"]["slug"], "biiquiz")
        keys = [template["key"] for template in queue["templates"]]
        self.assertEqual(keys[:3], ["news-card", "tip-card", "insight-card"])
        self.assertIn("story-cover", keys)
        self.assertEqual([p["id"] for p in queue["platforms"]], ["facebook", "linkedin", "instagram", "tiktok"])
        total = len(queue["items"])
        first = queue["items"][0]
        self.assertEqual(set(first), {"id", "title", "summary", "url", "source", "page", "brief"})
        self.save(brief_payload(), "--item", str(first["id"]))
        self.assertEqual(len(self.queue()["items"]), total - 1)
        everything = self.queue("--all")["items"]
        self.assertEqual(len(everything), total)
        self.assertEqual(next(i for i in everything if i["id"] == first["id"])["brief"]["prepared_by"], "claude-code")

    def test_save_validates_applies_and_respects_workspace(self):
        item = self.queue()["items"][0]["id"]
        err = StringIO()
        with self.assertRaises(CommandError):
            call_command(
                "save_brief", "--workspace", "biiquiz", "--item", str(item),
                stdin=StringIO(json.dumps(brief_payload(headline="h" * 131))), stdout=StringIO(), stderr=err,
            )
        self.assertIn("headline", err.getvalue())
        self.assertFalse(ContentBrief.objects.exists())

        saved = self.save(brief_payload(prepared_by="someone"), "--item", str(item), "--prepared-by", "claude-code", "--apply")
        self.assertEqual(saved["item"], item)
        self.assertEqual(saved["brief"]["prepared_by"], "claude-code")
        draft = Draft.objects.get(pk=saved["draft_id"])
        self.assertEqual((draft.title, draft.revision), (brief_payload()["headline"], 1))
        revised = self.save(brief_payload(headline="Second take"), "--item", str(item), "--apply")
        draft.refresh_from_db()
        self.assertEqual((revised["draft_id"], draft.revision, draft.title), (draft.pk, 2, "Second take"))

        other = Workspace.objects.create(name="Other", slug="other", owner=self.workspace.owner)
        with self.assertRaises(CommandError):
            call_command(
                "save_brief", "--workspace", other.slug, "--item", str(item),
                stdin=StringIO(json.dumps(brief_payload())), stdout=StringIO(), stderr=StringIO(),
            )

    def test_save_reads_file_and_requires_local_database(self):
        item = self.queue()["items"][0]["id"]
        path = os.path.join(self.enterContext(tempfile.TemporaryDirectory()), "brief.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(brief_payload(), handle)
        saved = self.save(None, "--item", str(item), "--file", path, stdin=False)
        self.assertIsNone(saved["draft_id"])
        with patch.dict(os.environ, {"SOCIAL_STUDIO_DB": ""}), self.assertRaises(CommandError):
            self.queue()
        with override_settings(DEMO_MODE=False), self.assertRaises(CommandError):
            self.queue()
