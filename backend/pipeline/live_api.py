import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.conf import settings as django_settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import OWNER_ROLES, workspace_for
from .composio_config import configuration_values, workspace_user
from .models import Draft, LinkedInConnection, LivePublication, ReviewDecision, SocialDestination
from .social_provider import ComposioUnavailable, LINKEDIN_MEMBER, connection_details, read_profile
from .views import Conflict, draft_for


class ProviderUnavailable(APIException):
    status_code = 503
    default_detail = "LinkedIn via Composio is unavailable. Check the server configuration or try refreshing the connection."


class PublishInput(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)
    author = serializers.CharField(max_length=120)
    destination = serializers.ChoiceField(choices=["legacy", "personal"], default="legacy")
    selection_version = serializers.UUIDField(required=False)


def config():
    values = configuration_values(
        "COMPOSIO_API_KEY", "COMPOSIO_LINKEDIN_AUTH_CONFIG_ID",
        "SOCIAL_STUDIO_LINKEDIN_AUTHOR", "COMPOSIO_LINKEDIN_TOOLKIT_VERSION",
        defaults={"COMPOSIO_LINKEDIN_TOOLKIT_VERSION": "20261210_00"},
    )
    return {
        "key": values["COMPOSIO_API_KEY"],
        "auth_config": values["COMPOSIO_LINKEDIN_AUTH_CONFIG_ID"],
        "author": values["SOCIAL_STUDIO_LINKEDIN_AUTHOR"],
        "version": values["COMPOSIO_LINKEDIN_TOOLKIT_VERSION"],
    }


def client(settings, upload_dir=None):
    os.environ.setdefault("COMPOSIO_CACHE_DIR", str(django_settings.BASE_DIR.parent / "output" / "composio"))
    try:
        from composio import Composio
    except ImportError as exc:
        raise ProviderUnavailable("Install backend/requirements-composio.txt to enable LinkedIn.") from exc
    options = {"api_key": settings["key"], "timeout": 15, "max_retries": 0, "allow_tracking": False}
    if upload_dir:
        options.update(
            dangerously_allow_auto_upload_download_files=True,
            file_upload_dirs=[upload_dir],
            file_download_dir=upload_dir,
        )
    return Composio(**options)


def connection_status(provider, connection, settings):
    if not connection or not connection.account_ref:
        return "not_connected"
    try:
        account = provider.connected_accounts.get(connection.account_ref)
    except Exception as exc:
        raise ProviderUnavailable() from exc
    if (
        account.id != connection.account_ref
        or account.user_id != str(connection.user_ref)
        or account.auth_config.id != settings["auth_config"]
        or account.toolkit.slug != "linkedin"
    ):
        return "not_connected"
    return "active" if account.status == "ACTIVE" and not getattr(account, "is_disabled", False) else "pending"


def publication_data(publication):
    return {"status": publication.status, "revision": publication.snapshot.number, "author": publication.author}


def personal_destination(workspace, *, lock=False):
    rows = SocialDestination.objects.select_for_update() if lock else SocialDestination.objects
    return rows.filter(workspace=workspace, platform=SocialDestination.Platform.LINKEDIN).exclude(account_ref="").first()


def personal_author(destination):
    if not destination or not LINKEDIN_MEMBER.fullmatch(destination.profile_id):
        return ""
    return f"urn:li:person:{destination.profile_id}"


LINKEDIN_POST_TOOL = "LINKEDIN_CREATE_LINKED_IN_POST"
LINKEDIN_POST_URN = re.compile(r"urn:li:(share|ugcPost|activity):[0-9]{1,40}")
AUTHOR_URN = re.compile(r"urn:li:(person|organization):[A-Za-z0-9_-]+")
VERSION = re.compile(r"\d{8}_\d{2}")


def send_linkedin_post(settings, user_id, account_ref, author, caption, png):
    """Post one image with its caption. Returns the raw tool result; exceptions propagate to the caller."""
    # The only uploadable path is the PNG staged by the server for this approved snapshot.
    with TemporaryDirectory(prefix="studio-linkedin-") as directory:
        image_path = Path(directory) / "approved.png"
        image_path.write_bytes(png)
        uploader = client(settings, directory)
        return uploader.tools.execute(
            LINKEDIN_POST_TOOL,
            user_id=user_id, connected_account_id=account_ref,
            version=settings["version"],
            arguments={"author": author, "commentary": caption, "images": [str(image_path)]},
        )


def linkedin_post_reference(result):
    """(post URN, public URL) from a successful tool result, or ("", "")."""
    body = result.get("data") if isinstance(result, dict) else None
    if isinstance(body, dict):
        for name in ("id", "x_restli_id"):
            value = str(body.get(name) or "")
            if LINKEDIN_POST_URN.fullmatch(value):
                return value, f"https://www.linkedin.com/feed/update/{value}/"
    return "", ""


def linkedin_readiness(workspace, settings=None):
    """None when stored state allows a scheduled LinkedIn post, else a short reason. No provider calls."""
    settings = settings or config()
    if not settings["key"] or not VERSION.fullmatch(settings["version"]):
        return "LinkedIn publishing is not configured on the server."
    if personal_author(personal_destination(workspace)):
        return None
    connection = LinkedInConnection.objects.filter(workspace=workspace).exclude(account_ref="").first()
    if connection and settings["auth_config"] and AUTHOR_URN.fullmatch(settings["author"]):
        return None
    return "Connect LinkedIn in Platforms."


class LinkedInTargetError(Exception):
    """The workspace's LinkedIn destination cannot be used now. The message is safe to store."""


def scheduled_linkedin_target(workspace, settings):
    """Re-verify the workspace's LinkedIn destination at send time. Returns (author, user_id, account_ref).

    Raises LinkedInTargetError for a definite problem; ProviderUnavailable/ComposioUnavailable when the check
    itself could not run (nothing was sent, safe to try again later).
    """
    reason = linkedin_readiness(workspace, settings)
    if reason:
        raise LinkedInTargetError(reason)
    provider = client(settings)
    destination = personal_destination(workspace)
    author = personal_author(destination)
    if author:
        user_id = workspace_user(workspace)
        state, _ = connection_details(provider, user_id, "linkedin", destination.account_ref, destination.auth_config_ref)
        if state != "active":
            raise LinkedInTargetError("Reconnect the selected LinkedIn profile in Platforms.")
        profile_id, _ = read_profile(provider, "linkedin", destination.account_ref)
        if profile_id != destination.profile_id:
            raise LinkedInTargetError("The LinkedIn profile changed. Verify and select it again in Platforms.")
        return author, user_id, destination.account_ref
    connection = LinkedInConnection.objects.get(workspace=workspace)
    if connection_status(provider, connection, settings) != "active":
        raise LinkedInTargetError("Reconnect LinkedIn in Platforms.")
    return settings["author"], str(connection.user_ref), connection.account_ref


class LinkedInStatus(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        settings = config()
        configured = bool(settings["key"] and settings["auth_config"])
        publish_configured = bool(
            configured and re.fullmatch(r"urn:li:(person|organization):[A-Za-z0-9_-]+", settings["author"])
            and re.fullmatch(r"\d{8}_\d{2}", settings["version"])
        )
        connection = LinkedInConnection.objects.filter(workspace=workspace).first()
        status = "not_connected"
        if configured and connection and connection.account_ref:
            try:
                status = connection_status(client(settings), connection, settings)
            except ProviderUnavailable:
                status = "unavailable"
        destinations = []
        personal = personal_destination(workspace)
        if personal and personal_author(personal) and settings["key"]:
            try:
                personal_status, _ = connection_details(
                    client(settings), workspace_user(workspace), "linkedin", personal.account_ref, personal.auth_config_ref,
                )
            except (ProviderUnavailable, ComposioUnavailable):
                personal_status = "unavailable"
            if personal_status == "active" and re.fullmatch(r"\d{8}_\d{2}", settings["version"]):
                destinations.append({
                    "destination": "personal", "author": personal_author(personal), "label": personal.profile_name,
                    "selection_version": str(personal.selection_version),
                })
        if publish_configured and status == "active":
            destinations.append({
                "destination": "legacy", "author": settings["author"],
                "label": f"Configured LinkedIn author ({settings['author']})",
            })
        publications = LivePublication.objects.filter(snapshot__draft__item__source__workspace=workspace).select_related("snapshot")
        return Response({
            "configured": configured, "publish_configured": publish_configured, "status": status,
            "author": settings["author"], "destinations": destinations,
            "publications": [{"draft_id": entry.snapshot.draft_id, **publication_data(entry)} for entry in publications],
        }, headers={"Cache-Control": "no-store"})


class LinkedInConnect(APIView):
    def post(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        settings = config()
        if not settings["key"] or not settings["auth_config"]:
            raise ProviderUnavailable()
        connection, _ = LinkedInConnection.objects.get_or_create(workspace=workspace)
        provider = client(settings)
        if connection_status(provider, connection, settings) == "active":
            raise Conflict("This project's LinkedIn account is already connected.")
        try:
            link = provider.connected_accounts.link(str(connection.user_ref), settings["auth_config"])
            url = urlsplit(link.redirect_url)
            hostname = url.hostname or ""
            if url.scheme != "https" or url.username or url.password or not (hostname == "composio.dev" or hostname.endswith(".composio.dev")):
                raise ValueError("Invalid hosted authorization URL.")
            if not link.id or len(link.id) > 160:
                raise ValueError("Invalid connection identifier.")
        except Exception as exc:
            raise ProviderUnavailable() from exc
        connection.account_ref = link.id
        connection.save(update_fields=["account_ref"])
        return Response({"authorization_url": link.redirect_url})


class PublishLinkedIn(APIView):
    def post(self, request, workspace_id, draft_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        serializer = PublishInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        publish = serializer.validated_data
        settings = config()
        if not settings["key"] or not re.fullmatch(r"\d{8}_\d{2}", settings["version"]):
            raise ProviderUnavailable()
        if publish["destination"] == "legacy":
            if not settings["auth_config"]:
                raise ProviderUnavailable()
            if not re.fullmatch(r"urn:li:(person|organization):[A-Za-z0-9_-]+", settings["author"]) or publish["author"] != settings["author"]:
                raise ValidationError({"author": "Confirm the currently configured LinkedIn author."})

        with transaction.atomic():
            draft = draft_for(workspace, draft_id, lock=True)
            revision = publish["revision"]
            if revision != draft.revision or draft.approved_revision != revision or draft.status != Draft.Status.APPROVED:
                raise Conflict("Approve the exact revision before publishing live. Mock scheduling is a separate action.")
            snapshot = draft.snapshots.get(number=revision)
            if "linkedin" not in snapshot.destinations or not ReviewDecision.objects.filter(snapshot=snapshot, outcome=ReviewDecision.Outcome.APPROVED).exists():
                raise Conflict("This revision was not approved for LinkedIn.")
            if not snapshot.preview_png:
                raise Conflict("This approved revision has no PNG. Render a new revision and approve it.")
            if LivePublication.objects.filter(snapshot__draft=draft).exists():
                raise Conflict("A live send was already attempted for this draft. Check LinkedIn before taking further action.")
            provider = client(settings)
            if publish["destination"] == "personal":
                destination = personal_destination(workspace, lock=True)
                author = personal_author(destination)
                if not author or author != publish["author"] or destination.selection_version != publish.get("selection_version"):
                    raise Conflict("The LinkedIn profile changed. Confirm the current destination.")
                user_id = workspace_user(workspace)
                account_ref = destination.account_ref
                state, _ = connection_details(provider, user_id, "linkedin", account_ref, destination.auth_config_ref)
                if state != "active":
                    raise Conflict("Reconnect the selected LinkedIn profile before publishing.")
                profile_id, _ = read_profile(provider, "linkedin", account_ref)
                if profile_id != destination.profile_id:
                    raise Conflict("The LinkedIn profile changed. Verify and select it again.")
            else:
                connection = get_object_or_404(LinkedInConnection.objects.select_for_update(), workspace=workspace)
                if connection_status(provider, connection, settings) != "active":
                    raise Conflict("Connect LinkedIn before publishing.")
                author, user_id, account_ref = settings["author"], str(connection.user_ref), connection.account_ref
            publication = LivePublication.objects.create(snapshot=snapshot, author=author, account_ref=account_ref)

        try:
            result = send_linkedin_post(settings, user_id, publication.account_ref, publication.author, snapshot.caption, snapshot.preview_png)
            publication.status = LivePublication.Status.PUBLISHED if result.get("successful") is True else LivePublication.Status.UNCONFIRMED
        except Exception:
            publication.status = LivePublication.Status.UNCONFIRMED
        publication.save(update_fields=["status"])
        return Response(publication_data(publication))
