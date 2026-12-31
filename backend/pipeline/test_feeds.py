import os
import socket
from io import StringIO
from threading import Event
from time import monotonic
from unittest.mock import MagicMock, patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from .models import Source, SourceItem, Workspace
from .rss import FeedUnavailable, connect_feed, fetch_feed


PUBLIC_ADDRESS = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 443))
FEED_ORIGIN = "https://news.example.org"
ATOM_FIXTURE = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Announcement</title><link rel="self" href="/api/1"/><link href="/news/1"/>
<summary type="html">&lt;b&gt;News&lt;/b&gt;</summary></entry>
<entry><title>Off site</title><link href="https://unrelated.example/news/1"/></entry>
</feed>"""


@patch.dict(os.environ, {"SOCIAL_STUDIO_RSS_ALLOWED_HOSTS": "news.example.org"})
class FeedTransportTests(SimpleTestCase):
    def test_unapproved_urls_never_connect(self):
        with patch("pipeline.rss.socket.getaddrinfo") as lookup:
            for url in (
                "http://news.example.org/feed/",
                "https://news.example.org:444/feed/",
                "https://news.example.org.attacker.example/feed/",
                "https://unapproved.example/feed/",
                "https://news.example.org@unapproved.example/feed/",
                "https://news.example.org/feed/#fragment",
            ):
                with self.subTest(url=url), self.assertRaises(ValidationError):
                    fetch_feed(url)
            lookup.assert_not_called()

    def test_every_dns_answer_must_be_public_before_connecting(self):
        for ip in ("127.0.0.1", "169.254.169.254", "100.64.0.1", "224.0.0.1", "::1", "fc00::1"):
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            unsafe = (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443))
            with self.subTest(ip=ip), patch("pipeline.rss.socket.getaddrinfo", return_value=[PUBLIC_ADDRESS, unsafe]):
                with patch("pipeline.rss.socket.socket") as opened, self.assertRaises(FeedUnavailable):
                    fetch_feed(f"{FEED_ORIGIN}/feed/")
                opened.assert_not_called()

    def test_tcp_connects_to_verified_ip_and_tls_uses_original_name(self):
        with (
            patch("pipeline.rss.socket.getaddrinfo", return_value=[PUBLIC_ADDRESS]) as lookup,
            patch("pipeline.rss.socket.socket") as opened,
            patch("pipeline.rss.ssl.create_default_context") as context,
        ):
            raw_socket = opened.return_value.__enter__.return_value
            connection = connect_feed("news.example.org", monotonic() + 10)
            lookup.assert_called_once()
            raw_socket.connect.assert_called_once_with(PUBLIC_ADDRESS[4])
            context.return_value.wrap_socket.assert_called_once_with(raw_socket, server_hostname="news.example.org")
            self.assertIs(connection, context.return_value.wrap_socket.return_value)

    def test_slow_dns_returns_a_feed_error_without_connecting(self):
        release_lookup = Event()
        lookup_finished = Event()

        def resolve(*args, **kwargs):
            release_lookup.wait(timeout=1)
            lookup_finished.set()
            return [PUBLIC_ADDRESS]

        with (
            patch("pipeline.rss.socket.getaddrinfo", side_effect=resolve),
            patch("pipeline.rss.socket.socket") as opened,
            patch("pipeline.rss.CONNECT_TIMEOUT", 0.05),
        ):
            try:
                with self.assertRaises(FeedUnavailable):
                    fetch_feed(f"{FEED_ORIGIN}/feed/")
                opened.assert_not_called()
            finally:
                release_lookup.set()
                lookup_finished.wait(timeout=1)

    def test_redirects_are_refused_without_connecting_to_the_target(self):
        with patch("pipeline.rss.connect_feed", return_value=MagicMock()) as connect, patch("pipeline.rss.HTTPSConnection") as http:
            response = http.return_value.getresponse.return_value.__enter__.return_value
            response.status = 302
            response.getheader.return_value = "https://172.16.0.1/feed/"
            with self.assertRaises(FeedUnavailable):
                fetch_feed(f"{FEED_ORIGIN}/feed/")
            connect.assert_called_once()

    def test_bounded_response_is_read_using_requested_feed_path(self):
        with (
            patch("pipeline.rss.connect_feed", return_value=MagicMock()),
            patch("pipeline.rss.HTTPSConnection") as http,
            patch("pipeline.rss.MAX_BYTES", 8),
        ):
            response = http.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read1.return_value = b"123456789"
            with self.assertRaises(FeedUnavailable):
                fetch_feed(f"{FEED_ORIGIN}/feed/?type=news")
            http.return_value.request.assert_called_once()
            self.assertEqual(http.return_value.request.call_args.args, ("GET", "/feed/?type=news"))
            response.read1.assert_called_once_with(9)


@override_settings(DEMO_MODE=True)
@patch.dict(os.environ, {"SOCIAL_STUDIO_RSS_ALLOWED_HOSTS": "news.example.org"})
class WorkspaceFeedTests(APITestCase):
    def setUp(self):
        self.workspaces = [self.client.post("/api/workspaces/", {
            "name": name.title(), "slug": name,
        }, format="json").data["id"] for name in ("alpha", "beta")]

    def add_feed(self, workspace_id, url):
        result = self.client.post(f"/api/workspaces/{workspace_id}/sources/", {
            "kind": "rss", "title": "Project news", "url": url,
        }, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        return result.data["id"]

    def test_same_feed_is_imported_independently_per_workspace(self):
        url = f"{FEED_ORIGIN}/atom/"
        with patch("pipeline.rss.read_feed", return_value=ATOM_FIXTURE):
            alpha, beta = (self.add_feed(workspace_id, url) for workspace_id in self.workspaces)
            self.assertEqual(
                self.client.post(f"/api/workspaces/{self.workspaces[0]}/sources/{beta}/refresh/").status_code,
                404,
            )
            self.assertEqual(
                self.client.post(f"/api/workspaces/{self.workspaces[0]}/sources/{alpha}/refresh/").status_code,
                200,
            )
        self.assertNotEqual(alpha, beta)
        for source_id in (alpha, beta):
            item = SourceItem.objects.get(source_id=source_id)
            self.assertEqual(item.url, f"{FEED_ORIGIN}/news/1")
            self.assertEqual(item.summary, "News")

    def test_six_project_sites_stay_isolated_across_recurring_refreshes(self):
        hosts = [f"project-{number}.example.org" for number in range(6)]

        def load_feed(url, deadline):
            return f"""<rss><channel><item><title>{url.hostname}</title>
                <link>https://{url.hostname}/announcement/</link></item></channel></rss>""".encode()

        sources = {}
        with (
            patch.dict(os.environ, {"SOCIAL_STUDIO_RSS_ALLOWED_HOSTS": ",".join(hosts)}),
            patch("pipeline.rss.read_feed", side_effect=load_feed) as fetch,
        ):
            for number, host in enumerate(hosts):
                created = self.client.post("/api/workspaces/", {
                    "name": f"Project {number}", "slug": f"project-{number}",
                }, format="json")
                self.assertEqual(created.status_code, 201, created.data)
                workspace_id = created.data["id"]
                self.add_feed(workspace_id, f"https://{host}/feed/")
                sources[workspace_id] = host

            call_command("refresh_feeds", stdout=StringIO())
            call_command("refresh_feeds", stdout=StringIO())
            self.assertEqual(fetch.call_count, 18)

        for workspace_id, host in sources.items():
            result = self.client.get(f"/api/workspaces/{workspace_id}/items/")
            self.assertEqual(result.status_code, 200)
            self.assertEqual([item["url"] for item in result.data], [f"https://{host}/announcement/"])

    def test_worker_continues_after_failure_and_can_limit_to_one_workspace(self):
        entries = {"entry": {"url": f"{FEED_ORIGIN}/news/1", "title": "News"}}
        alpha, beta = Workspace.objects.filter(pk__in=self.workspaces).order_by("slug")
        source_a = Source.objects.create(workspace=alpha, kind=Source.Kind.RSS, url=f"{FEED_ORIGIN}/alpha/")
        source_b = Source.objects.create(workspace=beta, kind=Source.Kind.RSS, url=f"{FEED_ORIGIN}/beta/")
        with patch("pipeline.management.commands.refresh_feeds.fetch_feed", side_effect=[FeedUnavailable, entries]) as fetch:
            with self.assertRaisesMessage(CommandError, "1 live feed(s) failed"):
                call_command("refresh_feeds", stdout=StringIO(), stderr=StringIO())
            self.assertEqual([call.args for call in fetch.call_args_list], [(source_a.url,), (source_b.url,)])
        self.assertEqual(source_a.items.count(), 0)
        self.assertEqual(source_b.items.count(), 1)

        with patch("pipeline.management.commands.refresh_feeds.fetch_feed", return_value=entries) as fetch:
            call_command("refresh_feeds", workspace="beta", stdout=StringIO())
            fetch.assert_called_once_with(source_b.url)
        self.assertEqual(source_b.items.count(), 1)
