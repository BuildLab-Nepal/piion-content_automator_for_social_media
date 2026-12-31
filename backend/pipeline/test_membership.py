from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .models import Draft, ReviewDecision, Workspace


@override_settings(DEMO_MODE=False)
class WorkspaceMembershipTests(APITestCase):
    password = "workspace-test-password"
    origin = "https://testserver"

    def sign_in(self, username):
        client = APIClient(enforce_csrf_checks=True)
        page = client.get("/api/account/", secure=True)
        self.assertContains(page, "Sign in to Social Studio")
        response = client.post("/api/account/", {
            "username": username,
            "password": self.password,
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
        }, secure=True, HTTP_ORIGIN=self.origin)
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        return client

    def write(self, client, url, payload=None, *, method="post", csrf=True):
        headers = {"HTTP_ORIGIN": self.origin}
        if csrf:
            headers["HTTP_X_CSRFTOKEN"] = client.cookies["csrftoken"].value
        return getattr(client, method)(url, payload or {}, format="json", secure=True, **headers)

    def test_session_roles_and_exact_revision(self):
        users = get_user_model()
        owner, editor, reviewer, outsider = [
            users.objects.create_user(name, password=self.password)
            for name in ["owner", "editor", "reviewer", "outsider"]
        ]
        workspace = Workspace.objects.create(name="Review project", slug="review-project", owner=owner)
        other = Workspace.objects.create(name="Other project", slug="other-project", owner=outsider)
        for user, role in [(editor, "editor"), (reviewer, "reviewer")]:
            call_command("workspace_member", workspace.slug, user.username, role, stdout=StringIO())
        owner_client, editor_client, reviewer_client, outside_client = [
            self.sign_in(user.username) for user in [owner, editor, reviewer, outsider]
        ]
        base = f"/api/workspaces/{workspace.pk}"
        self.assertEqual(self.client.get("/api/workspaces/", secure=True).status_code, 403)
        for client, expected in [
            (owner_client, [(workspace.pk, "owner")]),
            (editor_client, [(workspace.pk, "editor")]),
            (reviewer_client, [(workspace.pk, "reviewer")]),
            (outside_client, [(other.pk, "owner")]),
        ]:
            response = client.get("/api/workspaces/", secure=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual([(project["id"], project["role"]) for project in response.json()], expected)

        feed = {"kind": "rss", "title": "Fixture", "url": "https://example.org/education.xml"}
        self.assertEqual(self.write(editor_client, f"{base}/sources/", feed, csrf=False).status_code, 403)
        self.assertEqual(self.write(reviewer_client, f"{base}/sources/", feed).status_code, 403)
        self.assertEqual(self.write(outside_client, f"{base}/sources/", feed).status_code, 404)
        self.assertEqual(self.write(editor_client, f"{base}/sources/", feed).status_code, 201)
        item = editor_client.get(f"{base}/items/", secure=True).json()[0]
        created = self.write(editor_client, f"{base}/items/{item['id']}/draft/")
        self.assertEqual(created.status_code, 201)
        draft = created.json()
        route = f"{base}/drafts/{draft['id']}"
        self.assertEqual(reviewer_client.get(draft["preview_url"], secure=True).status_code, 200)
        self.assertEqual(outside_client.get(draft["preview_url"], secure=True).status_code, 404)
        self.assertEqual(outside_client.get(f"{route}/revisions/", secure=True).status_code, 404)
        self.assertEqual(outside_client.get(f"/api/workspaces/{other.pk}/drafts/{draft['id']}/", secure=True).status_code, 404)
        self.assertEqual(self.write(reviewer_client, f"{route}/", {"caption": "Edit"}, method="patch").status_code, 403)
        self.assertEqual(self.write(reviewer_client, f"{base}/templates/", {"catalog_key": "news"}).status_code, 403)

        revision = draft["revision"]
        self.assertEqual(self.write(editor_client, f"{route}/submit/", {"revision": revision}).status_code, 200)
        self.assertEqual(self.write(editor_client, f"{route}/request-changes/", {"revision": revision}).status_code, 403)
        returned = self.write(reviewer_client, f"{route}/request-changes/", {"revision": revision, "reason": "Clarify source."})
        self.assertEqual(returned.status_code, 200)
        submitted = self.write(editor_client, f"{route}/submit/", {"revision": revision})
        self.assertEqual(submitted.status_code, 200)
        current = submitted.json()["revision"]
        self.assertGreater(current, revision)
        self.assertEqual(self.write(reviewer_client, f"{route}/approve/", {"revision": revision}).status_code, 409)
        self.assertEqual(self.write(editor_client, f"{route}/approve/", {"revision": current}).status_code, 403)
        self.assertEqual(self.write(reviewer_client, f"{route}/approve/", {"revision": current}).status_code, 200)
        decisions = ReviewDecision.objects.filter(snapshot__draft_id=draft["id"]).order_by("snapshot__number")
        self.assertEqual(list(decisions.values_list("snapshot__number", "actor_id", "outcome")), [
            (revision, reviewer.pk, ReviewDecision.Outcome.CHANGES_REQUESTED),
            (current, reviewer.pk, ReviewDecision.Outcome.APPROVED),
        ])

        schedule = {"revision": current, "scheduled_at": (timezone.now() + timedelta(hours=1)).isoformat()}
        self.assertEqual(self.write(reviewer_client, f"{route}/schedule/", schedule).status_code, 403)
        self.assertEqual(self.write(editor_client, f"{route}/schedule/", schedule).status_code, 403)
        with patch("pipeline.live_api.config") as config:
            self.assertEqual(self.write(reviewer_client, f"{route}/publish-linkedin/", schedule).status_code, 403)
            self.assertEqual(self.write(editor_client, f"{base}/linkedin/connect/").status_code, 403)
            config.assert_not_called()
        self.assertEqual(self.write(owner_client, f"{route}/schedule/", schedule).status_code, 201)
        self.assertEqual(Draft.objects.get(pk=draft["id"]).deliveries.count(), 2)

        call_command("workspace_member", workspace.slug, reviewer.username, "revoke", stdout=StringIO())
        self.assertEqual(reviewer_client.get("/api/workspaces/", secure=True).json(), [])
        self.assertEqual(reviewer_client.get(draft["preview_url"], secure=True).status_code, 404)
        signed_out = self.write(owner_client, "/api/account/sign-out/")
        self.assertRedirects(signed_out, "/api/account/", fetch_redirect_response=False)
        self.assertEqual(owner_client.get("/api/workspaces/", secure=True).status_code, 403)
