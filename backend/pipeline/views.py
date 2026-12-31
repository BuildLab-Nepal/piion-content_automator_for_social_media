from django.conf import settings
from django.db import transaction
from django.db.models import BooleanField, Case, Exists, OuterRef, Value, When
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import EDIT_ROLES, OWNER, OWNER_ROLES, REVIEW_ROLES, accessible_workspaces, workspace_for
from .briefs import BriefSerializer, apply_brief, create_draft, platform_status, revise_draft, save_brief, stage_counts
from .media import html_preview, png_preview
from .fixtures import FIXTURE_FEEDS
from .rss import fetch_feed, store_entries
from .models import Delivery, Draft, DraftRevision, ReviewDecision, Source, SourceItem, TemplateVersion
from .publisher import destination_readiness, live_publishing_enabled
from .revisions import record_snapshot
from .serializers import (
    ApproveInputSerializer,
    DeliverySerializer,
    DestinationInputSerializer,
    DraftEditSerializer,
    DraftRevisionSerializer,
    DraftSerializer,
    RetryInputSerializer,
    ReviewRequestSerializer,
    ScheduleInputSerializer,
    SourceInputSerializer,
    SourceItemSerializer,
    SourceSerializer,
    WorkspaceSerializer,
)
from .services import collect_fixture, extract_paper


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"


class UploadTooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = "Paper upload exceeds the file size limit."
    default_code = "paper_upload_too_large"


def draft_for(workspace, draft_id, lock=False):
    drafts = Draft.objects.select_related("item__source")
    if lock:
        drafts = drafts.select_for_update()
    return get_object_or_404(drafts, pk=draft_id, item__source__workspace=workspace)


def enforce_revision(draft, options):
    if options.get("revision", draft.revision) != draft.revision:
        raise Conflict("This draft has changed. Reload the current revision.")



class Workspaces(APIView):
    def get(self, request):
        workspaces = accessible_workspaces(request.user)
        return Response(WorkspaceSerializer(workspaces, many=True).data)

    def post(self, request):
        serializer = WorkspaceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        workspace = serializer.save(owner=request.user)
        workspace.role = OWNER
        return Response(WorkspaceSerializer(workspace).data, status=status.HTTP_201_CREATED)


class Sources(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        return Response(SourceSerializer(workspace.sources.all(), many=True).data)

    def post(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        data = request.data
        if getattr(request, "paper_upload_limit_exceeded", False):
            raise UploadTooLarge()
        serializer = SourceInputSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        upload = data.pop("file", None)
        pages = extract_paper(upload) if upload is not None else []
        entries = None
        if data["kind"] == Source.Kind.RSS and data.get("url") not in FIXTURE_FEEDS:
            entries = fetch_feed(data["url"])

        with transaction.atomic():
            if entries is not None:
                source = Source.objects.filter(workspace=workspace, kind=Source.Kind.RSS, url=data["url"]).first()
                if source is None:
                    source = Source.objects.create(workspace=workspace, **data)
                store_entries(source, entries)
                return Response(SourceSerializer(source).data, status=status.HTTP_201_CREATED)

            source = Source.objects.create(workspace=workspace, **data)
            if source.kind == Source.Kind.RSS:
                collect_fixture(source)
            else:
                source.filename = upload.name
                source.status = Source.Status.ACTIVE if pages else Source.Status.NEEDS_REVIEW
                source.save(update_fields=["filename", "status"])
                SourceItem.objects.bulk_create([
                    SourceItem(
                        source=source,
                        origin_key=f"page-{page['page']}",
                        title=f"{source.title[:188]} · page {page['page']}",
                        summary=page["excerpt"],
                        page=page["page"],
                    )
                    for page in pages
                ])
        return Response(SourceSerializer(source).data, status=status.HTTP_201_CREATED)


class RefreshSource(APIView):
    def post(self, request, workspace_id, source_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        source = get_object_or_404(workspace.sources, pk=source_id, kind=Source.Kind.RSS)
        if source.url in FIXTURE_FEEDS:
            collect_fixture(source)
        else:
            entries = fetch_feed(source.url)
            with transaction.atomic():
                store_entries(source, entries)
        return Response(SourceSerializer(source).data)


class Items(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        items = SourceItem.objects.filter(source__workspace=workspace).select_related("source", "draft", "brief")
        return Response(SourceItemSerializer(items, many=True).data)


class GenerateDraft(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, item_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        item = get_object_or_404(SourceItem.objects.select_related("source"), pk=item_id, source__workspace=workspace)

        draft = Draft.objects.filter(item=item).first()
        if draft:
            return Response(DraftSerializer(draft).data)

        draft = create_draft(workspace, item)
        return Response(DraftSerializer(draft).data, status=status.HTTP_201_CREATED)


def item_for(workspace, item_id):
    return get_object_or_404(
        SourceItem.objects.select_related("source", "brief"), pk=item_id, source__workspace=workspace,
    )


class ItemBrief(APIView):
    def get(self, request, workspace_id, item_id):
        item = item_for(workspace_for(request, workspace_id), item_id)
        brief = getattr(item, "brief", None)
        if brief is None:
            raise Http404
        return Response(BriefSerializer(brief).data)

    @transaction.atomic
    def put(self, request, workspace_id, item_id):
        item = item_for(workspace_for(request, workspace_id, roles=EDIT_ROLES), item_id)
        serializer = BriefSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        brief = save_brief(item, serializer.validated_data)
        return Response(BriefSerializer(brief).data)


class ApplyBrief(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, item_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        item = item_for(workspace, item_id)
        if getattr(item, "brief", None) is None:
            raise Conflict("Save a brief for this item first.")
        draft, created = apply_brief(workspace, item)
        return Response(DraftSerializer(draft).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class Pipeline(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        readiness = destination_readiness(workspace)
        platforms = platform_status(workspace, include_account=workspace.role == OWNER)
        for row in platforms:
            row["ready"] = row["id"] in readiness and readiness[row["id"]] is None
            row["ready_reason"] = readiness.get(row["id"], "Scheduled publishing is not supported yet.")
        return Response({
            "counts": stage_counts(workspace),
            "platforms": platforms,
            "live_publishing": live_publishing_enabled(),
            "can_publish": workspace.role == OWNER,
        })


class Drafts(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        snapshots = DraftRevision.objects.filter(draft_id=OuterRef("pk"), number=OuterRef("revision"), preview_png__isnull=False)
        drafts = (
            Draft.objects.filter(item__source__workspace=workspace)
            .select_related("item__source")
            .defer("preview_html")
            .annotate(has_image=Exists(snapshots))
        )
        return Response(DraftSerializer(drafts, many=True).data)


class DraftDetail(APIView):
    def get(self, request, workspace_id, draft_id):
        draft = draft_for(workspace_for(request, workspace_id), draft_id)
        return Response(DraftSerializer(draft).data)

    @transaction.atomic
    def patch(self, request, workspace_id, draft_id):
        workspace = workspace_for(request, workspace_id, roles=EDIT_ROLES)
        draft = draft_for(workspace, draft_id, lock=True)
        if draft.status == Draft.Status.SCHEDULED:
            raise Conflict("A scheduled revision cannot be changed in this development workflow.")
        serializer = DraftEditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updates = serializer.validated_data
        enforce_revision(draft, updates)
        updates.pop("revision", None)
        template_version_id = updates.get("template_version_id")
        if template_version_id and template_version_id != draft.template_version_id:
            selectable = TemplateVersion.objects.filter(
                pk=template_version_id,
                template__workspace=workspace,
                template__active_version_id=template_version_id,
                status=TemplateVersion.Status.VALIDATED,
            ).exists()
            if not selectable:
                raise ValidationError({"template_version_id": "Select an active version in this workspace."})
        revise_draft(workspace, draft, updates)
        return Response(DraftSerializer(draft).data)


class DraftRevisions(APIView):
    def get(self, request, workspace_id, draft_id):
        draft = draft_for(workspace_for(request, workspace_id), draft_id)
        snapshots = draft.snapshots.select_related("review_decision").defer("preview_html", "preview_png").annotate(
            has_image=Case(
                When(preview_png__isnull=False, then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
        return Response(DraftRevisionSerializer(snapshots, many=True, context={"workspace_id": workspace_id}).data)


class DraftPreview(APIView):
    def get(self, request, workspace_id, draft_id, revision=None):
        draft = draft_for(workspace_for(request, workspace_id), draft_id)
        snapshot = get_object_or_404(draft.snapshots.defer("preview_png"), number=revision or draft.revision)
        return html_preview(snapshot.preview_html)


class DraftImage(APIView):
    def get(self, request, workspace_id, draft_id, revision):
        draft = draft_for(workspace_for(request, workspace_id), draft_id)
        snapshot = get_object_or_404(draft.snapshots.defer("preview_html"), number=revision)
        if snapshot.preview_png is None:
            raise Http404
        return png_preview(snapshot.preview_png)


class SubmitDraft(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, draft_id):
        draft = draft_for(workspace_for(request, workspace_id, roles=EDIT_ROLES), draft_id, lock=True)
        serializer = DestinationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        enforce_revision(draft, data)
        destinations = sorted(data.get("destinations", draft.destinations))
        if draft.status == Draft.Status.IN_REVIEW and destinations == sorted(draft.destinations):
            return Response(DraftSerializer(draft).data)
        if draft.status not in {Draft.Status.DRAFT, Draft.Status.CHANGES_REQUESTED}:
            raise Conflict("Only an editable draft can be submitted for review.")
        new_snapshot = draft.status == Draft.Status.CHANGES_REQUESTED or destinations != sorted(draft.destinations)
        if settings.BACKGROUND_RENDER or new_snapshot:
            previous = draft.snapshots.only("preview_png", "render_config").get(number=draft.revision)
        if settings.BACKGROUND_RENDER and previous.preview_png is None:
            if draft.status == Draft.Status.CHANGES_REQUESTED:
                raise Conflict("Save an edited revision and wait for its PNG before submitting it.")
            raise Conflict("Wait for the PNG preview before submitting this revision.")
        if new_snapshot:
            draft.revision += 1
        draft.destinations = destinations
        draft.status = Draft.Status.IN_REVIEW
        draft.review_note = ""
        draft.save(update_fields=["destinations", "status", "review_note", "revision"])
        if new_snapshot:
            record_snapshot(draft, previous.preview_png, previous.render_config)
        return Response(DraftSerializer(draft).data)


class ApproveDraft(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, draft_id):
        draft = draft_for(workspace_for(request, workspace_id, roles=REVIEW_ROLES), draft_id, lock=True)
        serializer = ApproveInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        enforce_revision(draft, data)
        if sorted(data.get("destinations", draft.destinations)) != sorted(draft.destinations):
            raise Conflict("Approve the same destinations that were submitted for review.")
        if draft.status != Draft.Status.IN_REVIEW:
            raise Conflict("Submit this revision for review before approval.")
        snapshot = draft.snapshots.only("number", "destinations").get(number=draft.revision)
        if sorted(snapshot.destinations) != sorted(draft.destinations):
            raise Conflict("The reviewed destinations have changed. Submit a new revision.")
        ReviewDecision.objects.create(snapshot=snapshot, actor=request.user, outcome=ReviewDecision.Outcome.APPROVED)
        draft.status = Draft.Status.APPROVED
        draft.approved_revision = snapshot.number
        draft.save(update_fields=["status", "approved_revision"])
        return Response(DraftSerializer(draft).data)


class RequestChanges(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, draft_id):
        draft = draft_for(workspace_for(request, workspace_id, roles=REVIEW_ROLES), draft_id, lock=True)
        serializer = ReviewRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        enforce_revision(draft, data)
        if draft.status != Draft.Status.IN_REVIEW:
            raise Conflict("Only a revision in review can be returned for changes.")
        snapshot = draft.snapshots.only("number").get(number=draft.revision)
        draft.status = Draft.Status.CHANGES_REQUESTED
        draft.review_note = data.get("reason", "")
        ReviewDecision.objects.create(
            snapshot=snapshot, actor=request.user, outcome=ReviewDecision.Outcome.CHANGES_REQUESTED,
            note=draft.review_note,
        )
        draft.save(update_fields=["status", "review_note"])
        return Response(DraftSerializer(draft).data)


class ScheduleDraft(APIView):
    @transaction.atomic
    def post(self, request, workspace_id, draft_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        draft = draft_for(workspace, draft_id, lock=True)
        serializer = ScheduleInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        enforce_revision(draft, data)
        destinations = sorted(data.get("destinations", draft.destinations))
        scheduled_at = data["scheduled_at"]
        if draft.approved_revision != draft.revision or destinations != sorted(draft.destinations):
            raise Conflict("Schedule the approved revision for its approved destinations.")
        if draft.status == Draft.Status.SCHEDULED:
            deliveries = list(draft.deliveries.filter(revision=draft.revision))
            if deliveries and all(delivery.scheduled_at == scheduled_at for delivery in deliveries):
                return Response(DeliverySerializer(deliveries, many=True).data)
            raise Conflict("This revision already has a schedule.")
        if draft.status != Draft.Status.APPROVED:
            raise Conflict("Approve this revision before scheduling.")
        if scheduled_at <= timezone.now():
            raise ValidationError({"scheduled_at": "Choose a time in the future."})
        readiness = destination_readiness(workspace)
        problems = {destination: readiness.get(destination) for destination in destinations if readiness.get(destination)}
        if problems and live_publishing_enabled():
            names = dict(Delivery.Destination.choices)
            listed = " ".join(f"{names.get(key, key)}: {reason}" for key, reason in problems.items())
            raise ValidationError({"destinations": f"Not ready for live publishing. {listed}"})
        deliveries = Delivery.objects.bulk_create([
            Delivery(draft=draft, revision=draft.revision, destination=destination, scheduled_at=scheduled_at)
            for destination in destinations
        ])
        draft.status = Draft.Status.SCHEDULED
        draft.save(update_fields=["status"])
        # The response stays a list; in simulated mode each row carries any readiness warning.
        rows = DeliverySerializer(deliveries, many=True).data
        for row in rows:
            row["warning"] = problems.get(row["destination"])
        return Response(rows, status=status.HTTP_201_CREATED)


class Deliveries(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for(request, workspace_id)
        deliveries = Delivery.objects.filter(draft__item__source__workspace=workspace).select_related("draft__item__source")
        return Response(DeliverySerializer(deliveries, many=True).data)


class RetryDelivery(APIView):
    """Put a failed delivery back in the queue now. An uncertain one needs explicit confirmation."""

    @transaction.atomic
    def post(self, request, workspace_id, delivery_id):
        workspace = workspace_for(request, workspace_id, roles=OWNER_ROLES)
        delivery = get_object_or_404(
            Delivery.objects.select_for_update().select_related("draft__item__source"),
            pk=delivery_id, draft__item__source__workspace=workspace,
        )
        serializer = RetryInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if delivery.status == Delivery.Status.UNCERTAIN:
            if not serializer.validated_data["confirm_not_posted"]:
                raise Conflict("This post may already be live. Check the account, then confirm it was not posted.")
        elif delivery.status != Delivery.Status.FAILED:
            raise Conflict("Only failed or uncertain deliveries can be retried.")
        delivery.status = Delivery.Status.SCHEDULED
        delivery.scheduled_at = timezone.now()
        delivery.last_error = ""
        delivery.claimed_at = None
        delivery.save(update_fields=["status", "scheduled_at", "last_error", "claimed_at"])
        return Response(DeliverySerializer(delivery).data)
