from uuid import uuid4

from django.conf import settings
from django.db import models


class Workspace(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=100, unique=True)
    timezone = models.CharField(max_length=64, default="Asia/Kathmandu")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        ordering = ["name", "pk"]


class WorkspaceMember(models.Model):
    class Role(models.TextChoices):
        EDITOR = "editor", "Editor"
        REVIEWER = "reviewer", "Reviewer"

    workspace = models.ForeignKey(Workspace, related_name="memberships", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=12, choices=Role.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "user"], name="unique_workspace_member"),
            models.CheckConstraint(condition=models.Q(role__in=["editor", "reviewer"]), name="valid_workspace_role"),
        ]


class Source(models.Model):
    class Kind(models.TextChoices):
        RSS = "rss", "RSS feed"
        PAPER = "paper", "Paper"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        NEEDS_REVIEW = "needs_review", "Needs review"

    workspace = models.ForeignKey(Workspace, related_name="sources", on_delete=models.CASCADE)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    title = models.CharField(max_length=200)
    url = models.URLField(blank=True)
    filename = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class SourceItem(models.Model):
    source = models.ForeignKey(Source, related_name="items", on_delete=models.CASCADE)
    origin_key = models.CharField(max_length=128)
    title = models.CharField(max_length=200)
    summary = models.TextField()
    url = models.URLField(blank=True)
    page = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["source", "origin_key"], name="unique_item_within_source"),
        ]


class ContentBrief(models.Model):
    """Context prepared for one source item (by Claude or an editor) before it becomes a draft."""

    item = models.OneToOneField(SourceItem, related_name="brief", on_delete=models.CASCADE)
    angle = models.CharField(max_length=300)
    key_points = models.JSONField(default=list)
    headline = models.CharField(max_length=130)
    summary = models.CharField(max_length=600)
    caption = models.TextField(max_length=3000)
    platform_captions = models.JSONField(default=dict, blank=True)
    hashtags = models.JSONField(default=list, blank=True)
    template_key = models.SlugField(max_length=48, blank=True)
    prepared_by = models.CharField(max_length=60, default="editor")
    updated_at = models.DateTimeField(auto_now=True)


class WorkspaceTemplate(models.Model):
    workspace = models.ForeignKey(Workspace, related_name="templates", on_delete=models.CASCADE)
    key = models.SlugField(max_length=48)
    name = models.CharField(max_length=100)
    active_version = models.ForeignKey(
        "TemplateVersion", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "key"], name="unique_template_within_workspace"),
        ]


class TemplateVersion(models.Model):
    class Format(models.TextChoices):
        SQUARE = "square", "Square"
        PORTRAIT = "portrait", "Portrait"
        LANDSCAPE = "landscape", "Landscape"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        VALIDATED = "validated", "Validated"

    template = models.ForeignKey(WorkspaceTemplate, related_name="versions", on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    format = models.CharField(max_length=12, choices=Format.choices)
    primary_color = models.CharField(max_length=7)
    checksum = models.CharField(max_length=64)
    source_html = models.TextField()
    preview_html = models.TextField(blank=True)
    preview_png = models.BinaryField(null=True, blank=True, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    validated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["template", "number"], name="unique_template_version_number"),
        ]


class Draft(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_REVIEW = "in_review", "In review"
        CHANGES_REQUESTED = "changes_requested", "Changes requested"
        APPROVED = "approved", "Approved"
        SCHEDULED = "scheduled", "Scheduled"

    item = models.OneToOneField(SourceItem, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    summary = models.TextField()
    caption = models.TextField()
    revision = models.PositiveIntegerField(default=1)
    approved_revision = models.PositiveIntegerField(null=True, blank=True)
    destinations = models.JSONField(default=list)
    preview_html = models.TextField()
    template_version = models.ForeignKey(TemplateVersion, on_delete=models.PROTECT, null=True, blank=True)
    review_note = models.TextField(blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class DraftRevision(models.Model):
    draft = models.ForeignKey(Draft, related_name="snapshots", on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    summary = models.TextField()
    caption = models.TextField()
    source = models.CharField(max_length=200)
    source_url = models.URLField(blank=True)
    source_page = models.PositiveSmallIntegerField(null=True, blank=True)
    destinations = models.JSONField(default=list)
    template_version = models.ForeignKey(TemplateVersion, on_delete=models.PROTECT, null=True, blank=True)
    preview_html = models.TextField()
    preview_png = models.BinaryField(null=True, blank=True, editable=False)
    checksum = models.CharField(max_length=64)
    # Resolved brand, settings and template used for this snapshot (logos as sha256, never bytes).
    # NULL for revisions recorded before project branding existed.
    render_config = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["draft", "number"], name="unique_draft_revision_number"),
        ]


class ReviewDecision(models.Model):
    class Outcome(models.TextChoices):
        APPROVED = "approved", "Approved"
        CHANGES_REQUESTED = "changes_requested", "Changes requested"

    snapshot = models.OneToOneField(DraftRevision, related_name="review_decision", on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    outcome = models.CharField(max_length=24, choices=Outcome.choices)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Delivery(models.Model):
    class Destination(models.TextChoices):
        FACEBOOK = "facebook", "Facebook"
        LINKEDIN = "linkedin", "LinkedIn"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        SENDING = "sending", "Sending"
        PUBLISHED = "published", "Published"
        FAILED = "failed", "Failed"
        UNCERTAIN = "uncertain", "Uncertain"
        MOCK_PUBLISHED = "mock_published", "Mock published"

    draft = models.ForeignKey(Draft, related_name="deliveries", on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()
    destination = models.CharField(max_length=16, choices=Destination.choices)
    scheduled_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    external_id = models.CharField(max_length=120, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    # Short, fixed wording written by the publisher; never a provider reply or credential.
    last_error = models.CharField(max_length=300, blank=True)
    post_url = models.URLField(max_length=300, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["scheduled_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["draft", "revision", "destination"], name="unique_revision_destination"),
        ]


class LinkedInConnection(models.Model):
    workspace = models.OneToOneField(Workspace, on_delete=models.CASCADE)
    user_ref = models.UUIDField(default=uuid4, unique=True, editable=False)
    account_ref = models.CharField(max_length=160, blank=True)


class FacebookPage(models.Model):
    """The Facebook Page a workspace posts to, chosen in the studio after Composio authorization."""

    workspace = models.OneToOneField(Workspace, related_name="facebook_page", on_delete=models.CASCADE)
    account_ref = models.CharField(max_length=160)
    page_id = models.CharField(max_length=30)
    page_name = models.CharField(max_length=200)
    updated_at = models.DateTimeField(auto_now=True)


class LivePublication(models.Model):
    class Status(models.TextChoices):
        SUBMITTING = "submitting", "Submitting"
        PUBLISHED = "published", "Published"
        UNCONFIRMED = "unconfirmed", "Outcome unconfirmed"

    snapshot = models.OneToOneField(DraftRevision, related_name="live_publication", on_delete=models.PROTECT)
    author = models.CharField(max_length=120)
    account_ref = models.CharField(max_length=160)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SUBMITTING)
    created_at = models.DateTimeField(auto_now_add=True)


class SocialDestination(models.Model):
    class Platform(models.TextChoices):
        LINKEDIN = "linkedin", "LinkedIn"
        INSTAGRAM = "instagram", "Instagram"
        TIKTOK = "tiktok", "TikTok"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    platform = models.CharField(max_length=12, choices=Platform.choices)
    account_ref = models.CharField(max_length=160, blank=True)
    auth_config_ref = models.CharField(max_length=160, blank=True)
    profile_id = models.CharField(max_length=160, blank=True)
    profile_name = models.CharField(max_length=200, blank=True)
    selection_version = models.UUIDField(default=uuid4, editable=False)
    pending_account_ref = models.CharField(max_length=160, blank=True)
    pending_config_ref = models.CharField(max_length=160, blank=True)
    pending_version = models.UUIDField(default=uuid4, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "platform"], name="unique_social_destination"),
        ]


class BrandProfile(models.Model):
    """A project's branding, applied to every template render. Absent until first saved."""

    class Font(models.TextChoices):
        INTER = "inter", "Inter"
        SYSTEM = "system", "System"
        SERIF = "serif", "Serif"
        ROUNDED = "rounded", "Rounded"
        MONO = "mono", "Monospace"
        DEVANAGARI = "devanagari", "Devanagari"

    workspace = models.OneToOneField(Workspace, related_name="brand_profile", on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    tagline = models.CharField(max_length=120, blank=True)
    primary_color = models.CharField(max_length=7)
    secondary_color = models.CharField(max_length=7)
    background_color = models.CharField(max_length=7)
    text_color = models.CharField(max_length=7)
    website = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    email = models.CharField(max_length=254, blank=True)
    address = models.CharField(max_length=200, blank=True)
    social_handles = models.JSONField(default=dict, blank=True)
    font_key = models.CharField(max_length=16, choices=Font.choices, default=Font.INTER)
    primary_logo = models.BinaryField(null=True, blank=True, editable=False)
    primary_logo_mime = models.CharField(max_length=16, blank=True)
    secondary_logo = models.BinaryField(null=True, blank=True, editable=False)
    secondary_logo_mime = models.CharField(max_length=16, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class BrandAsset(models.Model):
    """A project's permanent image (photo or graphic) that templates can show, e.g. as the main image."""

    workspace = models.ForeignKey(Workspace, related_name="brand_assets", on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    data = models.BinaryField(editable=False)
    mime = models.CharField(max_length=16)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class TemplateCustomization(models.Model):
    """Saved, validated per-project overrides of one shared template's editable properties."""

    workspace = models.ForeignKey(Workspace, related_name="template_customizations", on_delete=models.CASCADE)
    template_key = models.SlugField(max_length=48)
    overrides = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "template_key"], name="unique_template_customization"),
        ]
