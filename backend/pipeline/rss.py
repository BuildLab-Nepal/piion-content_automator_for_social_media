import hashlib
import os
import socket
import ssl
from concurrent.futures import Future
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address
from threading import BoundedSemaphore, Thread, Timer
from time import monotonic
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from rest_framework.exceptions import APIException, ValidationError

from .models import Source, SourceItem


NASA_FEED = "https://www.nasa.gov/news-release/feed/"
MAX_BYTES = 2 * 1024 * 1024
MAX_ITEMS = 20
FETCH_TIMEOUT = 10
CONNECT_TIMEOUT = 4
ATOM = "{http://www.w3.org/2005/Atom}"
DNS_SLOTS = BoundedSemaphore(4)


class FeedUnavailable(APIException):
    status_code = 502
    default_detail = "The RSS publisher is unavailable or returned an invalid feed."


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value, limit):
    parser = PlainText()
    parser.feed(value or "")
    return " ".join(" ".join(parser.parts).split())[:limit]


def https_url(value):
    if "\\" in value or any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("Invalid URL.")
    url = urlsplit(value)
    if (
        url.scheme != "https" or not url.hostname or url.username is not None
        or url.password is not None or url.port not in (None, 443)
    ):
        raise ValueError("Expected an HTTPS URL on port 443.")
    return url


def parse_feed(data, feed_url=NASA_FEED):
    document = data.decode("utf-8-sig")
    if "<!DOCTYPE" in document.upper():
        raise ValueError("Document type declarations are unsupported.")
    root = ElementTree.fromstring(document)
    site = https_url(feed_url).hostname.removeprefix("www.")
    if root.tag == "rss":
        items = root.iterfind("./channel/item")
    elif root.tag == f"{ATOM}feed":
        items = root.iterfind(f"{ATOM}entry")
    else:
        raise ValueError("Expected an RSS or Atom feed.")
    entries = {}
    for count, item in enumerate(items):
        if count == MAX_ITEMS:
            break
        if root.tag == "rss":
            href = item.findtext("link")
            title = item.findtext("title")
            summary = item.findtext("description")
        else:
            href = next((link.get("href") for link in item.iterfind(f"{ATOM}link") if link.get("rel", "alternate") == "alternate"), None)
            title = item.findtext(f"{ATOM}title")
            summary = item.findtext(f"{ATOM}summary") or item.findtext(f"{ATOM}content")
        title = plain(title, 200)
        if not href or not title:
            continue
        try:
            url = urljoin(feed_url, href.strip())
            link = https_url(url)
        except ValueError:
            continue
        if len(url) > 200 or (link.hostname != site and not link.hostname.endswith(f".{site}")):
            continue
        key = hashlib.sha256(url.encode()).hexdigest()
        entries[key] = {
            "title": title,
            "summary": plain(summary, 500),
            "url": url,
        }
    return entries


def approved_feed(value):
    try:
        url = https_url(value)
        if url.fragment:
            raise ValueError("A feed URL cannot contain a fragment.")
    except ValueError as exc:
        raise ValidationError({"url": "Enter an HTTPS feed URL without credentials or a fragment."}) from exc
    approved_hosts = {host.strip().lower() for host in os.environ.get("SOCIAL_STUDIO_RSS_ALLOWED_HOSTS", "").split(",")}
    if value != NASA_FEED and url.hostname not in approved_hosts:
        raise ValidationError({"url": "This feed host is not approved for collection."})
    return url


def public_addresses(host, deadline):
    # The system resolver can outlive a request deadline. Bound both the caller's wait and pending resolver work.
    remaining_time(deadline)
    if not DNS_SLOTS.acquire(blocking=False):
        raise TimeoutError("Feed DNS lookup capacity is busy.")
    result = Future()

    def resolve():
        try:
            result.set_result(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP))
        except (OSError, ValueError) as exc:
            result.set_exception(exc)
        finally:
            DNS_SLOTS.release()

    try:
        Thread(target=resolve, daemon=True).start()
    except RuntimeError as exc:
        DNS_SLOTS.release()
        raise OSError("Feed DNS lookup could not start.") from exc
    addresses = result.result(timeout=min(CONNECT_TIMEOUT, remaining_time(deadline)))
    for _, _, _, _, address in addresses:
        ip = ip_address(address[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "is_site_local", False):
            raise ValueError("Feed destinations must use public addresses.")
    return addresses


def remaining_time(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("Feed request timed out.")
    return remaining


def connect_feed(host, deadline):
    context = ssl.create_default_context()
    for family, kind, protocol, _, address in public_addresses(host, deadline):
        with socket.socket(family, kind, protocol) as raw_socket:
            raw_socket.settimeout(min(CONNECT_TIMEOUT, remaining_time(deadline)))
            try:
                raw_socket.connect(address)
                raw_socket.settimeout(min(CONNECT_TIMEOUT, remaining_time(deadline)))
                return context.wrap_socket(raw_socket, server_hostname=host)
            except OSError:
                continue
    raise OSError("Could not connect to the feed host.")


def interrupt_read(connection):
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def read_feed(url, deadline):
    host = url.hostname
    path = url.path or "/"
    if url.query:
        path += f"?{url.query}"

    # Use the validated address directly for TCP and the original hostname for TLS and HTTP.
    connection = HTTPSConnection(host)
    with connect_feed(host, deadline) as secured_socket:
        connection.sock = secured_socket
        timer = Timer(remaining_time(deadline), interrupt_read, args=(secured_socket,))
        timer.daemon = True
        timer.start()
        try:
            connection.request("GET", path, headers={
                "User-Agent": "Social Studio RSS Reader/1.0",
                "Accept": "application/rss+xml, application/atom+xml, application/xml",
            })
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ValueError("Feed publisher did not return a successful response.")
                body = bytearray()
                while len(body) <= MAX_BYTES:
                    chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
                    remaining_time(deadline)
                    if not chunk:
                        return body
                    body.extend(chunk)
        finally:
            timer.cancel()
    raise ValueError("Feed publisher exceeded the response size limit.")


def fetch_feed(url):
    approved_url = approved_feed(url)
    try:
        return parse_feed(read_feed(approved_url, monotonic() + FETCH_TIMEOUT), url)
    except (HTTPException, OSError, ValueError, ElementTree.ParseError) as exc:
        raise FeedUnavailable() from exc


def store_entries(source, entries):
    SourceItem.objects.bulk_create(
        [SourceItem(source=source, origin_key=key, **fields) for key, fields in entries.items()],
        ignore_conflicts=True,
    )
    source.status = Source.Status.ACTIVE
    source.save(update_fields=["status"])
