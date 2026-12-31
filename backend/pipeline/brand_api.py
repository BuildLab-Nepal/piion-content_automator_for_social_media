"""Project brand settings and logo uploads, scoped to one workspace."""

import hashlib

from django.db import transaction
from django.http import Http404, HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView

from .access import EDIT_ROLES, workspace_for
from .branding import (
    COLOR, FIELD_CHECKS, FONT_STACKS, HANDLE, HANDLE_PLATFORMS, LOGO_SLOTS, MAX_ASSETS, clean_text, profile_for,
    unsaved_profile, validate_asset, validate_logo,
)
from .models import BrandAsset, BrandProfile, TemplateCustomization


BRAND_FIELDS = [
    "name", "tagline", "primary_color", "secondary_color", "background_color", "text_color",
    "website", "phone", "email", "address", "social_handles", "font_key",
]
# Read-only fields from GET that may be sent back unchanged in a PUT.
ECHO_FIELDS = {"primary_logo_url", "secondary_logo_url", "saved", "updated_at", "font_options", "workspace_id"}


class BrandInput(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    tagline = serializers.CharField(max_length=120, required=False, allow_blank=True)
    primary_color = serializers.RegexField(COLOR.pattern, required=False)
    secondary_color = serializers.RegexField(COLOR.pattern, required=False)
    background_color = serializers.RegexField(COLOR.pattern, required=False)
    text_color = serializers.RegexField(COLOR.pattern, required=False)
    website = serializers.CharField(max_length=200, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=32, required=False, allow_blank=True)
    email = serializers.CharField(max_length=254, required=False, allow_blank=True)
    address = serializers.CharField(max_length=200, required=False, allow_blank=True)
    social_handles = serializers.DictField(child=serializers.CharField(allow_blank=True, max_length=61), required=False)
    font_key = serializers.ChoiceField(choices=list(FONT_STACKS), required=False)

    def validate(self, attrs):
        unknown = set(self.initial_data) - set(BRAND_FIELDS) - ECHO_FIELDS
        if unknown:
            raise serializers.ValidationError({name: "Unknown field." for name in sorted(unknown)})
        for field in ("name", "tagline", "website", "phone", "email", "address"):
            if field in attrs:
                attrs[field] = clean_text(attrs[field])
        if "name" in attrs and not attrs["name"]:
            raise serializers.ValidationError({"name": "The brand name cannot be empty."})
        for field, check in FIELD_CHECKS.items():
            if field in attrs:
                try:
                    check(attrs[field])
                except ValidationError as error:
                    raise serializers.ValidationError({field: error.detail}) from None
        for field in ("primary_color", "secondary_color", "background_color", "text_color"):
            if field in attrs:
                attrs[field] = attrs[field].upper()
        return attrs

    def validate_social_handles(self, value):
        unknown = set(value) - set(HANDLE_PLATFORMS)
        if unknown:
            raise serializers.ValidationError(f"Unsupported platforms: {', '.join(sorted(unknown))}.")
        handles = {}
        for platform, raw in value.items():
            raw = raw.strip()
            if not raw:
                continue
            match = HANDLE.fullmatch(raw)
            if match is None:
                raise serializers.ValidationError({platform: "Use 1-60 letters, digits, '_', '.' or '-'."})
            handles[platform] = match.group(1)
        return handles


def logo_url(workspace_id, profile, slot):
    data = getattr(profile, LOGO_SLOTS[slot]) if profile is not None else None
    if not data:
        return None
    version = hashlib.sha256(bytes(data)).hexdigest()[:8]
    return reverse("brand-logo", kwargs={"workspace_id": workspace_id, "slot": slot}) + f"?v={version}"


def brand_payload(workspace, profile=None):
    saved = profile if profile is not None else profile_for(workspace)
    current = saved or unsaved_profile(workspace)
    handles = current.social_handles or {}
    return {
        "workspace_id": workspace.pk,
        **{field: getattr(current, field) for field in BRAND_FIELDS if field != "social_handles"},
        "social_handles": {platform: handles.get(platform, "") for platform in HANDLE_PLATFORMS},
        "font_options": list(FONT_STACKS),
        "primary_logo_url": logo_url(workspace.pk, saved, "primary"),
        "secondary_logo_url": logo_url(workspace.pk, saved, "secondary"),
        "saved": saved is not None,
        "updated_at": saved.updated_at if saved is not None else None,
    }


def locked_profile(workspace):
    """The workspace's profile row, created from the current defaults on first write."""
    profile = BrandProfile.objects.select_for_update().filter(workspace=workspace).first()
    if profile is None:
        profile = unsaved_profile(workspace)
        profile.save(force_insert=True)
    return profile


class Brand(APIView):
    def get(self, request, workspace_id):
        return Response(brand_payload(workspace_for(request, workspace_id)))

    @transaction.atomic
    def put(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        if not isinstance(request.data, dict):
            raise ValidationError("Send the brand settings as a JSON object.")
        serializer = BrandInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = locked_profile(workspace)
        for field, value in serializer.validated_data.items():
            setattr(profile, field, value)
        profile.save()
        return Response(brand_payload(workspace, profile))


class BrandLogo(APIView):
    def get(self, request, workspace_id, slot):
        workspace = workspace_for(request, workspace_id)
        if slot not in LOGO_SLOTS:
            raise Http404
        profile = profile_for(workspace)
        data = getattr(profile, LOGO_SLOTS[slot]) if profile is not None else None
        if not data:
            raise Http404
        response = HttpResponse(bytes(data), content_type=getattr(profile, f"{LOGO_SLOTS[slot]}_mime"))
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, max-age=3600"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response

    @transaction.atomic
    def post(self, request, workspace_id, slot):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        if slot not in LOGO_SLOTS:
            raise Http404
        data, mime, width, height = validate_logo(request.FILES.get("file"))
        profile = locked_profile(workspace)
        setattr(profile, LOGO_SLOTS[slot], data)
        setattr(profile, f"{LOGO_SLOTS[slot]}_mime", mime)
        profile.save()
        return Response({**brand_payload(workspace, profile), "uploaded": {"slot": slot, "width": width, "height": height}})

    @transaction.atomic
    def delete(self, request, workspace_id, slot):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        if slot not in LOGO_SLOTS:
            raise Http404
        profile = BrandProfile.objects.select_for_update().filter(workspace=workspace).first()
        if profile is not None:
            setattr(profile, LOGO_SLOTS[slot], None)
            setattr(profile, f"{LOGO_SLOTS[slot]}_mime", "")
            profile.save()
        return Response(brand_payload(workspace, profile))


def image_response(data, mime):
    response = HttpResponse(bytes(data), content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, max-age=3600"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


def asset_payload(asset):
    return {
        "id": asset.pk, "name": asset.name, "mime": asset.mime, "width": asset.width, "height": asset.height,
        "size": len(asset.data), "created_at": asset.created_at,
        "url": reverse("brand-asset", kwargs={"workspace_id": asset.workspace_id, "asset_id": asset.pk})
        + f"?v={asset.sha256[:8]}",
    }


class BrandAssets(APIView):
    """The project's permanent image library. Images are kept until someone deletes them."""

    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        # ``size`` needs the bytes; the library is capped at MAX_ASSETS, so loading them is bounded.
        assets = BrandAsset.objects.filter(workspace=workspace)
        return Response({"assets": [asset_payload(asset) for asset in assets], "limit": MAX_ASSETS})

    @transaction.atomic
    def post(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        upload = request.FILES.get("file")
        data, mime, width, height = validate_asset(upload)
        if BrandAsset.objects.select_for_update().filter(workspace=workspace).count() >= MAX_ASSETS:
            raise ValidationError({"file": f"The library holds up to {MAX_ASSETS} images. Delete one first."})
        name = clean_text(str(request.data.get("name") or getattr(upload, "name", "") or "Image"))[:120] or "Image"
        asset = BrandAsset.objects.create(
            workspace=workspace, name=name, data=data, mime=mime, width=width, height=height,
            sha256=hashlib.sha256(data).hexdigest(),
        )
        return Response(asset_payload(asset), status=201)


class BrandAssetDetail(APIView):
    def get(self, request, workspace_id, asset_id):
        workspace = workspace_for(request, workspace_id)
        asset = BrandAsset.objects.filter(workspace=workspace, pk=asset_id).first()
        if asset is None:
            raise Http404
        return image_response(asset.data, asset.mime)

    @transaction.atomic
    def delete(self, request, workspace_id, asset_id):
        """Remove an image from the library. Layouts that used it fall back to their own image;
        drafts already rendered keep their stored copy."""
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        deleted, _ = BrandAsset.objects.filter(workspace=workspace, pk=asset_id).delete()
        if not deleted:
            raise Http404
        for row in TemplateCustomization.objects.select_for_update().filter(workspace=workspace):
            kept = {name: value for name, value in row.overrides.items()
                    if not (name.endswith("_asset") and value == asset_id)}
            if kept != row.overrides:
                row.overrides = kept
                row.save(update_fields=["overrides", "updated_at"])
        return Response(status=204)
