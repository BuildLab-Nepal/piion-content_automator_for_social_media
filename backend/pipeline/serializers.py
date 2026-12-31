from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from rest_framework.reverse import reverse

from .briefs import brief_data, item_brief, item_stage
from .models import Delivery, Draft, DraftRevision, ReviewDecision, Source, SourceItem, Workspace


class WorkspaceSerializer(serializers.ModelSerializer):
    role = serializers.CharField(read_only=True)

    class Meta:
        model = Workspace
        fields = ["id", "name", "slug", "timezone", "role"]

    def validate_timezone(self, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise serializers.ValidationError("Enter an IANA time zone such as Asia/Kathmandu.") from None
        return value


class SourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Source
        fields = ["id", "kind", "title", "url", "filename", "status", "created_at"]


class SourceInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Source.Kind.choices)
    title = serializers.CharField(max_length=200)
    url = serializers.URLField(required=False, allow_blank=True)
    file = serializers.FileField(required=False)

    def validate(self, data):
        if data["kind"] == Source.Kind.PAPER:
            if not data.get("file"):
                raise serializers.ValidationError({"file": "Select a PDF."})
            if data.get("url"):
                raise serializers.ValidationError({"url": "Upload a PDF file directly."})
        else:
            if not data.get("url", "").startswith(("https://", "http://")):
                raise serializers.ValidationError({"url": "Enter an HTTP or HTTPS RSS URL."})
            if data.get("file"):
                raise serializers.ValidationError({"file": "RSS feeds only use an RSS URL."})
        return data


class SourceItemSerializer(serializers.ModelSerializer):
    source = serializers.CharField(source="source.title")
    source_id = serializers.IntegerField()
    draft_id = serializers.SerializerMethodField()
    brief = serializers.SerializerMethodField()
    stage = serializers.SerializerMethodField()

    class Meta:
        model = SourceItem
        fields = ["id", "title", "summary", "source", "source_id", "url", "page", "draft_id", "brief", "stage"]

    def get_draft_id(self, obj):
        draft = getattr(obj, "draft", None)
        return draft.pk if draft is not None else None

    def get_brief(self, obj):
        return brief_data(item_brief(obj))

    def get_stage(self, obj):
        return item_stage(obj)


class DraftSerializer(serializers.ModelSerializer):
    template_version_id = serializers.IntegerField(read_only=True)
    source = serializers.CharField(source="item.source.title")
    url = serializers.URLField(source="item.url")
    page = serializers.IntegerField(source="item.page")
    preview_url = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    render_status = serializers.SerializerMethodField()

    class Meta:
        model = Draft
        fields = [
            "id", "title", "summary", "caption", "source", "url", "page", "status",
            "revision", "preview_url", "image_url", "render_status", "destinations", "review_note", "template_version_id",
        ]

    def get_preview_url(self, obj):
        return reverse("revision-preview", kwargs={
            "workspace_id": obj.item.source.workspace_id,
            "draft_id": obj.pk,
            "revision": obj.revision,
        })

    def snapshot_has_image(self, obj):
        if not hasattr(obj, "has_image"):
            obj.has_image = obj.snapshots.filter(number=obj.revision, preview_png__isnull=False).exists()
        return obj.has_image

    def get_image_url(self, obj):
        if not self.snapshot_has_image(obj):
            return None
        return reverse("revision-image", kwargs={
            "workspace_id": obj.item.source.workspace_id,
            "draft_id": obj.pk,
            "revision": obj.revision,
        })

    def get_render_status(self, obj):
        if self.snapshot_has_image(obj):
            return "ready"
        if settings.BACKGROUND_RENDER and obj.status == Draft.Status.DRAFT:
            return "pending"
        return "unavailable"


class ReviewDecisionSerializer(serializers.ModelSerializer):
    actor_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = ReviewDecision
        fields = ["outcome", "actor_id", "note", "created_at"]


class DraftRevisionSerializer(serializers.ModelSerializer):
    review_decision = ReviewDecisionSerializer(read_only=True)
    url = serializers.URLField(source="source_url")
    page = serializers.IntegerField(source="source_page")
    template_version_id = serializers.IntegerField(read_only=True)
    preview_url = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = DraftRevision
        fields = [
            "number", "title", "summary", "caption", "source", "url", "page", "destinations",
            "checksum", "template_version_id", "preview_url", "image_url", "created_at", "review_decision",
        ]

    def media_url(self, obj, name):
        return reverse(name, kwargs={
            "workspace_id": self.context["workspace_id"],
            "draft_id": obj.draft_id,
            "revision": obj.number,
        })

    def get_preview_url(self, obj):
        return self.media_url(obj, "revision-preview")

    def get_image_url(self, obj):
        return self.media_url(obj, "revision-image") if obj.has_image else None


class DraftEditSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    caption = serializers.CharField(max_length=3000, required=False)
    summary = serializers.CharField(max_length=1200, required=False)
    revision = serializers.IntegerField(min_value=1, required=False)
    template_version_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)


class DestinationInputSerializer(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)
    destinations = serializers.ListField(
        child=serializers.ChoiceField(choices=Delivery.Destination.choices), min_length=1, max_length=2, required=False,
    )

    def validate_destinations(self, values):
        if len(values) != len(set(values)):
            raise serializers.ValidationError("Choose each platform once.")
        return values


class ApproveInputSerializer(DestinationInputSerializer):
    revision = serializers.IntegerField(min_value=1)


class ScheduledTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        try:
            parsed = parse_datetime(value) if isinstance(value, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.utcoffset() is None:
            raise serializers.ValidationError("Enter an ISO datetime with a timezone offset.")
        return super().to_internal_value(value)


class ScheduleInputSerializer(DestinationInputSerializer):
    revision = serializers.IntegerField(min_value=1)
    scheduled_at = ScheduledTimeField()


class ReviewRequestSerializer(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class DeliverySerializer(serializers.ModelSerializer):
    title = serializers.CharField(source="draft.title")
    draft_id = serializers.IntegerField()
    workspace_id = serializers.IntegerField(source="draft.item.source.workspace_id", read_only=True)

    class Meta:
        model = Delivery
        fields = [
            "id", "draft_id", "title", "revision", "destination", "scheduled_at", "status", "external_id",
            "attempts", "last_error", "post_url", "sent_at", "workspace_id",
        ]


class RetryInputSerializer(serializers.Serializer):
    confirm_not_posted = serializers.BooleanField(default=False)
