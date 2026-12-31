from django.db import transaction
from django.db.models import BooleanField, Case, Value, When
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView

from .access import EDIT_ROLES, workspace_for
from .media import html_preview, png_preview
from .branding import check_assets, editable_properties, resolve_render, saved_customizations, validate_overrides
from .models import TemplateCustomization, TemplateVersion, WorkspaceTemplate
from .rendering import (
    CATALOG, DEFAULT_COLOR, EDITORIAL, KIT_ROOT, capture_png, catalog_formats, catalog_source,
    checksum, validate_template_source,
)
from .views import Conflict


class RegisterTemplateInput(serializers.Serializer):
    catalog_key = serializers.ChoiceField(choices=list(CATALOG))
    name = serializers.CharField(max_length=100, required=False)

    def validate(self, attrs):
        reject_unknown_fields(self.initial_data, {"catalog_key", "name"})
        return attrs


class CreateVersionInput(serializers.Serializer):
    format = serializers.ChoiceField(choices=TemplateVersion.Format.choices)
    primary_color = serializers.RegexField(r"\A#[0-9a-fA-F]{6}\Z", default=DEFAULT_COLOR)

    def validate(self, attrs):
        reject_unknown_fields(self.initial_data, {"format", "primary_color"})
        return attrs


class QuickSetupInput(serializers.Serializer):
    key = serializers.ChoiceField(choices=list(CATALOG))
    primary_color = serializers.RegexField(r"\A#[0-9a-fA-F]{6}\Z", default=DEFAULT_COLOR)
    format = serializers.ChoiceField(choices=TemplateVersion.Format.choices, default=TemplateVersion.Format.SQUARE)

    def validate(self, attrs):
        reject_unknown_fields(self.initial_data, {"key", "primary_color", "format"})
        check_format(attrs["key"], attrs["format"])
        return attrs


def reject_unknown_fields(data, allowed):
    if set(data) - allowed:
        raise ValidationError("Only a shipped template and listed configuration fields are supported.")


def check_format(key, value):
    if value not in catalog_formats(key):
        raise ValidationError({"format": "Choose a supported format for this layout."})


class TemplateVersionSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    preview_url = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = TemplateVersion
        fields = ["id", "number", "format", "primary_color", "checksum", "status", "preview_url", "image_url", "created_at"]

    def get_status(self, version):
        return "active" if version.template.active_version_id == version.pk else version.status

    def media_url(self, version, route):
        return reverse(route, kwargs={
            "workspace_id": version.template.workspace_id, "version_id": version.pk,
        })

    def get_preview_url(self, version):
        return self.media_url(version, "template-preview") if version.validated_at else None

    def get_image_url(self, version):
        has_image = version.has_image if hasattr(version, "has_image") else version.preview_png is not None
        return self.media_url(version, "template-image") if has_image else None


class WorkspaceTemplateSerializer(serializers.ModelSerializer):
    versions = serializers.SerializerMethodField()

    class Meta:
        model = WorkspaceTemplate
        fields = ["id", "key", "name", "active_version_id", "versions"]

    def get_versions(self, template):
        versions = template.versions.defer("source_html", "preview_html", "preview_png").annotate(
            has_image=Case(
                When(preview_png__isnull=False, then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
        return TemplateVersionSerializer(versions, many=True).data


def template_for(workspace, template_id, lock=False):
    templates = WorkspaceTemplate.objects.select_for_update() if lock else WorkspaceTemplate.objects.all()
    return get_object_or_404(templates, pk=template_id, workspace=workspace)


def version_for(workspace, version_id):
    return get_object_or_404(
        TemplateVersion.objects.select_related("template"), pk=version_id, template__workspace=workspace,
    )


def create_version(template, config):
    """Add the next version of a locked template from its trusted catalog source."""
    check_format(template.key, config["format"])
    source_html = catalog_source(template.key)
    validate_template_source(source_html)
    previous_number = template.versions.values_list("number", flat=True).first()
    return TemplateVersion.objects.create(
        template=template,
        number=(previous_number or 0) + 1,
        checksum=checksum({"source_html": source_html, **config}),
        source_html=source_html,
        **config,
    )


def validate_version(version):
    """Render the fixture card (HTML and, when enabled, PNG) and mark the version validated."""
    if version.status == TemplateVersion.Status.VALIDATED:
        return version
    validate_template_source(version.source_html)
    html, _ = resolve_render(
        version.template.workspace, version.template.key, render_format=version.format,
        source_html=version.source_html, fallback_color=version.primary_color, template_version_id=version.pk,
    )
    png = capture_png(html, version.format)
    TemplateVersion.objects.filter(pk=version.pk, status=TemplateVersion.Status.DRAFT).update(
        preview_html=html, preview_png=png, status=TemplateVersion.Status.VALIDATED, validated_at=timezone.now(),
    )
    version.refresh_from_db()
    return version


def activate_version(workspace, version):
    """Make a validated version its template's active version. Call inside a transaction."""
    if version.status != TemplateVersion.Status.VALIDATED:
        raise Conflict("Validate this template version before activation.")
    template = template_for(workspace, version.template_id, lock=True)
    template.active_version = version
    template.save(update_fields=["active_version"])
    version.template = template
    return template


class WorkspaceTemplates(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        return Response({
            "catalog": [
                {
                    "key": key, "name": name, "formats": catalog_formats(key),
                    "category": EDITORIAL.get(key, {}).get("category", "Original layouts"),
                    "description": EDITORIAL.get(key, {}).get("description", ""),
                    "preview_format": EDITORIAL.get(key, {}).get("default_format", "square"),
                    # Static kit sample PNG kept for the existing gallery; branded renders live under catalog/.
                    "preview_url": reverse("template-catalog-sample", kwargs={"workspace_id": workspace.pk, "key": key}),
                }
                for key, (name, _) in CATALOG.items()
            ],
            "templates": WorkspaceTemplateSerializer(workspace.templates.all(), many=True).data,
        })

    @transaction.atomic
    def post(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        serializer = RegisterTemplateInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        key = data["catalog_key"]
        template, created = WorkspaceTemplate.objects.get_or_create(
            workspace=workspace, key=key, defaults={"name": data.get("name", CATALOG[key][0])},
        )
        return Response(WorkspaceTemplateSerializer(template).data, status=201 if created else 200)


class TemplateCatalogSample(APIView):
    def get(self, request, workspace_id, key):
        workspace_for(request, workspace_id)
        if key not in CATALOG:
            raise Http404
        preview = KIT_ROOT / EDITORIAL.get(key, {}).get("preview", f"previews/{key}.png")
        try:
            response = png_preview(preview.read_bytes())
        except FileNotFoundError:
            raise Http404 from None
        response["Cache-Control"] = "private, max-age=3600"
        return response


class TemplateVersions(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, template_id):
        template = template_for(workspace_for(request, workspace_id, roles=EDIT_ROLES), template_id, lock=True)
        serializer = CreateVersionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = create_version(template, serializer.validated_data)
        return Response(TemplateVersionSerializer(version).data, status=status.HTTP_201_CREATED)


class ValidateTemplateVersion(APIView):
    def post(self, request, workspace_id, version_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        version = validate_version(version_for(workspace, version_id))
        return Response(TemplateVersionSerializer(version).data)


class ActivateTemplateVersion(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, version_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        version = version_for(workspace, version_id)
        activate_version(workspace, version)
        return Response(TemplateVersionSerializer(version).data)


class TemplateQuickSetup(APIView):
    """Register a catalog template if needed, then create, validate and activate a version in one step."""

    def post(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        serializer = QuickSetupInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        key = data["key"]
        with transaction.atomic():
            template, _ = WorkspaceTemplate.objects.get_or_create(
                workspace=workspace, key=key, defaults={"name": CATALOG[key][0]},
            )
            template = template_for(workspace, template.pk, lock=True)
            version = create_version(template, {"format": data["format"], "primary_color": data["primary_color"]})
        # Rendering runs outside the transaction so the browser never holds the database lock.
        validate_version(version)
        with transaction.atomic():
            template = activate_version(workspace, version)
        return Response(WorkspaceTemplateSerializer(template).data, status=status.HTTP_201_CREATED)


class TemplatePreview(APIView):
    def get(self, request, workspace_id, version_id):
        version = version_for(workspace_for(request, workspace_id), version_id)
        if not version.validated_at:
            raise Http404
        return html_preview(version.preview_html)


class TemplateImage(APIView):
    def get(self, request, workspace_id, version_id):
        version = version_for(workspace_for(request, workspace_id), version_id)
        if version.preview_png is None:
            raise Http404
        return png_preview(version.preview_png)


# ------------------------------------------------------------------ branded catalog and customization

def catalog_key(key):
    if key not in CATALOG:
        raise Http404
    return key


def catalog_entry(workspace, key, customization):
    entry = EDITORIAL.get(key, {})
    formats = catalog_formats(key)
    default_format = entry.get("default_format", "square")
    route = {"workspace_id": workspace.pk, "key": key}
    return {
        "key": key, "name": CATALOG[key][0],
        "category": entry.get("category", "Original layouts"),
        "category_id": entry.get("category_id", "original"),
        "description": entry.get("description", ""),
        "formats": formats,
        "default_format": default_format if default_format in formats else formats[0],
        "editable_properties": editable_properties(key),
        "customization": customization,
        "preview_url": reverse("template-catalog-preview", kwargs=route),
        "image_url": reverse("template-catalog-image", kwargs=route),
    }


def requested_format(key, value):
    if value in (None, ""):
        return None
    if value not in catalog_formats(key):
        raise ValidationError({"format": "Choose a supported format for this layout."})
    return value


class PreviewInput(serializers.Serializer):
    overrides = serializers.DictField(required=False, default=dict)
    format = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        reject_unknown_fields(self.initial_data, {"overrides", "format"})
        return attrs


class CustomizationInput(serializers.Serializer):
    overrides = serializers.DictField()

    def validate(self, attrs):
        reject_unknown_fields(self.initial_data, {"overrides", "updated_at", "template_key"})
        return attrs


class TemplateCatalog(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        saved = saved_customizations(workspace)
        return Response([catalog_entry(workspace, key, saved.get(key)) for key in CATALOG])


class FormatQueryView(APIView):
    """``?format=square`` names a card size here, not a DRF response renderer."""

    def perform_content_negotiation(self, request, force=False):
        return super().perform_content_negotiation(request, force=True)


class TemplateCatalogPreview(FormatQueryView):
    """Resolved HTML for a catalog template with this project's brand and sample content."""

    def get(self, request, workspace_id, key):
        workspace = workspace_for(request, workspace_id)
        key = catalog_key(key)
        html, _ = resolve_render(workspace, key, render_format=requested_format(key, request.query_params.get("format")))
        return html_preview(html)

    def post(self, request, workspace_id, key):
        """Unsaved editor state: render with the given overrides on top of the saved customization. Nothing is stored."""
        workspace = workspace_for(request, workspace_id)
        key = catalog_key(key)
        serializer = PreviewInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        html, _ = resolve_render(
            workspace, key, overrides=data["overrides"], render_format=requested_format(key, data.get("format")),
        )
        return html_preview(html)


class RenderedImages:
    """Small in-process PNG cache keyed by the resolved HTML, bounded by total bytes."""

    def __init__(self, budget=48 * 1024 * 1024):
        from collections import OrderedDict

        self.items = OrderedDict()
        self.budget = budget
        self.size = 0

    def get(self, key):
        value = self.items.get(key)
        if value is not None:
            self.items.move_to_end(key)
        return value

    def put(self, key, value):
        if key in self.items or len(value) > self.budget:
            return
        self.items[key] = value
        self.size += len(value)
        while self.size > self.budget:
            _, dropped = self.items.popitem(last=False)
            self.size -= len(dropped)


RENDERED_IMAGES = RenderedImages()


class TemplateCatalogImage(FormatQueryView):
    def get(self, request, workspace_id, key):
        from django.conf import settings

        workspace = workspace_for(request, workspace_id)
        key = catalog_key(key)
        if not settings.RENDER_PNG:
            raise Http404
        html, config = resolve_render(workspace, key, render_format=requested_format(key, request.query_params.get("format")))
        cache_key = checksum({"html": html, "format": config["format"]})
        png = RENDERED_IMAGES.get(cache_key)
        if png is None:
            png = capture_png(html, config["format"])
            if png is None:
                raise Http404
            RENDERED_IMAGES.put(cache_key, png)
        response = png_preview(png)
        response["Cache-Control"] = "private, no-store"
        return response


class TemplateCustomizationDetail(APIView):
    def payload(self, workspace, key, row):
        return {
            "template_key": key,
            "overrides": row.overrides if row is not None else None,
            "updated_at": row.updated_at if row is not None else None,
            "editable_properties": editable_properties(key),
        }

    def get(self, request, workspace_id, key):
        workspace = workspace_for(request, workspace_id)
        key = catalog_key(key)
        row = TemplateCustomization.objects.filter(workspace=workspace, template_key=key).first()
        return Response(self.payload(workspace, key, row))

    @transaction.atomic
    def put(self, request, workspace_id, key):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        key = catalog_key(key)
        serializer = CustomizationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        overrides = validate_overrides(key, serializer.validated_data["overrides"])
        check_assets(workspace, overrides)
        row, _ = TemplateCustomization.objects.update_or_create(
            workspace=workspace, template_key=key, defaults={"overrides": overrides},
        )
        return Response(self.payload(workspace, key, row))

    @transaction.atomic
    def delete(self, request, workspace_id, key):
        """Reset to project defaults."""
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        key = catalog_key(key)
        TemplateCustomization.objects.filter(workspace=workspace, template_key=key).delete()
        return Response(self.payload(workspace, key, None))
