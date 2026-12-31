from uuid import uuid4

from django.db import transaction
from django.http import Http404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import OWNER_ROLES, workspace_for
from .composio_config import configuration_values, workspace_user
from .models import FacebookPage, SocialDestination
from .social_provider import connection_details, create_client, read_profile, start_authorization, tiktok_config
from .views import Conflict


NO_STORE = {"Cache-Control": "no-store"}


class SelectionInput(serializers.Serializer):
    attempt = serializers.UUIDField()
    profile = serializers.RegexField(r"\A[A-Za-z0-9_-]{1,160}\Z")


def selected_profile(destination):
    if destination and destination.account_ref:
        return {"name": destination.profile_name, "version": str(destination.selection_version)}
    return None


def destination_for(workspace, platform, *, lock=False):
    queryset = SocialDestination.objects.select_for_update() if lock else SocialDestination.objects
    return queryset.filter(workspace=workspace, platform=platform).first()


class Integrations(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        rows = {row.platform: row for row in SocialDestination.objects.filter(workspace=workspace)}
        page = FacebookPage.objects.filter(workspace=workspace).values_list("page_name", flat=True).first()
        return Response({
            "platforms": [
                {"platform": platform, "selected": selected_profile(rows.get(platform))}
                for platform in SocialDestination.Platform.values
            ],
            "facebook": {"name": page} if page else None,
        }, headers=NO_STORE)


class Integration(APIView):
    def context(self, request, workspace_id, platform):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        if platform not in SocialDestination.Platform.values:
            raise Http404
        return workspace

    def get(self, request, workspace_id, platform):
        workspace = self.context(request, workspace_id, platform)
        row = destination_for(workspace, platform)
        result = {"status": "not_connected", "selected": selected_profile(row), "candidate": None}
        values = configuration_values("COMPOSIO_API_KEY", "COMPOSIO_TIKTOK_AUTH_CONFIG_ID")
        if not values["COMPOSIO_API_KEY"]:
            return Response({**result, "status": "key_missing"}, headers=NO_STORE)

        user_id = workspace_user(workspace)
        provider = create_client(values["COMPOSIO_API_KEY"])
        if row and row.account_ref:
            result["status"], _ = connection_details(
                provider, user_id, platform, row.account_ref, row.auth_config_ref,
            )
        if row and row.pending_account_ref:
            status, _ = connection_details(
                provider, user_id, platform, row.pending_account_ref, row.pending_config_ref,
            )
            result["authorization_status"] = status
            if status == "active":
                profile_id, name = read_profile(provider, platform, row.pending_account_ref)
                result["candidate"] = {"id": profile_id, "name": name, "attempt": str(row.pending_version)}
        elif platform == SocialDestination.Platform.TIKTOK and not result["selected"]:
            if not tiktok_config(provider, values["COMPOSIO_TIKTOK_AUTH_CONFIG_ID"]):
                result["status"] = "config_missing"
        return Response(result, headers=NO_STORE)

    def post(self, request, workspace_id, platform):
        workspace = self.context(request, workspace_id, platform)
        values = configuration_values("COMPOSIO_API_KEY", "COMPOSIO_TIKTOK_AUTH_CONFIG_ID")
        if not values["COMPOSIO_API_KEY"]:
            raise Conflict("Configure the Composio project API key first.")
        provider = create_client(values["COMPOSIO_API_KEY"])
        auth_config = ""
        if platform == SocialDestination.Platform.TIKTOK:
            auth_config = tiktok_config(provider, values["COMPOSIO_TIKTOK_AUTH_CONFIG_ID"])
            if not auth_config:
                raise Conflict("Set up one enabled custom TikTok OAuth configuration in Composio.")
        link = start_authorization(provider, workspace_user(workspace), platform, auth_config)
        SocialDestination.objects.update_or_create(
            workspace=workspace, platform=platform,
            defaults={
                "pending_account_ref": link.id, "pending_config_ref": auth_config, "pending_version": uuid4(),
            },
        )
        return Response({"authorization_url": link.redirect_url}, headers=NO_STORE)

    def patch(self, request, workspace_id, platform):
        workspace = self.context(request, workspace_id, platform)
        selection = SelectionInput(data=request.data)
        selection.is_valid(raise_exception=True)
        attempt = selection.validated_data["attempt"]
        row = destination_for(workspace, platform)
        if not row or not row.pending_account_ref or row.pending_version != attempt:
            raise Conflict("Check the current authorization before selecting a profile.")
        key = configuration_values("COMPOSIO_API_KEY")["COMPOSIO_API_KEY"]
        if not key:
            raise Conflict("Configure the Composio project API key first.")
        provider = create_client(key)
        status, auth_config = connection_details(
            provider, workspace_user(workspace), platform, row.pending_account_ref, row.pending_config_ref,
        )
        if status != "active":
            raise Conflict("Finish authorization before selecting the profile.")
        profile_id, name = read_profile(provider, platform, row.pending_account_ref)
        if profile_id != selection.validated_data["profile"]:
            raise Conflict("The profile changed. Check the connection and confirm the current profile.")

        with transaction.atomic():
            current = destination_for(workspace, platform, lock=True)
            if not current or current.pending_version != attempt or not current.pending_account_ref:
                raise Conflict("The authorization changed. Check the connection and confirm the current profile.")
            current.account_ref = current.pending_account_ref
            current.auth_config_ref = auth_config
            current.profile_id = profile_id
            current.profile_name = name
            current.selection_version = uuid4()
            current.pending_account_ref = ""
            current.pending_config_ref = ""
            current.pending_version = uuid4()
            current.save()
        return Response({"status": "active", "selected": selected_profile(current)}, headers=NO_STORE)

    def delete(self, request, workspace_id, platform):
        workspace = self.context(request, workspace_id, platform)
        with transaction.atomic():
            row = destination_for(workspace, platform, lock=True)
            if row and row.account_ref:
                # Keep the authorized account available for reuse when there is no replacement pending.
                if not row.pending_account_ref:
                    row.pending_account_ref = row.account_ref
                    row.pending_config_ref = row.auth_config_ref
                row.pending_version = uuid4()
                row.account_ref = row.auth_config_ref = row.profile_id = row.profile_name = ""
                row.selection_version = uuid4()
                row.save()
        return Response(status=204, headers=NO_STORE)
