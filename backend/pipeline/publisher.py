"""Scheduled delivery worker.

Each due Delivery is claimed with a conditional UPDATE (scheduled -> sending), so two workers never send the
same row. Outcomes:

- published / mock_published: the provider (or the simulation) accepted the post.
- failed: nothing was sent (invalid schedule, missing image, rejected before posting). The owner may retry.
- uncertain: the request may have reached the provider. Never retried automatically; the owner checks the
  account and confirms before retrying, because a retry could post twice.

Stored errors use fixed wording from this module only. Provider replies and exceptions can contain account
metadata or credentials, so they are never copied into the database or logs.
"""

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.db.models import F
from django.utils import timezone

from .composio_config import configuration_values
from .models import Delivery, Draft, LivePublication, ReviewDecision


LIVE_SETTING = "SOCIAL_STUDIO_LIVE_PUBLISH"
# Attempts allowed when the pre-send connection check itself is unavailable (nothing was sent).
MAX_VERIFY_ATTEMPTS = 3
# A row still `sending` after this long belongs to a worker that stopped mid-send.
STALE_SENDING = timedelta(minutes=15)
# Composio refused the request itself (bad input, auth, missing account, rate limit) before running the tool.
REJECTED_STATUS_CODES = frozenset({400, 401, 403, 404, 422, 429})


def live_publishing_enabled():
    """Read on every call so editing env/local.env takes effect without a restart. Only "1" means live."""
    return configuration_values(LIVE_SETTING)[LIVE_SETTING] == "1"


@dataclass(frozen=True)
class Outcome:
    status: str
    error: str = ""
    external_id: str = ""
    post_url: str = ""


def failed(reason):
    return Outcome(Delivery.Status.FAILED, error=reason)


def uncertain(reason):
    return Outcome(Delivery.Status.UNCERTAIN, error=reason)


RETRY_LATER = "retry_later"


def retry_later(reason):
    return Outcome(RETRY_LATER, error=reason)


def destination_readiness(workspace):
    """{platform: None if a scheduled post can be attempted, else a short reason}. Stored state only."""
    from .facebook_provider import FacebookConfigurationError, settings_for_workspace
    from .live_api import linkedin_readiness

    try:
        facebook = None if settings_for_workspace(workspace) else "Choose a Facebook Page in Platforms."
    except FacebookConfigurationError:
        facebook = "Facebook publishing is not configured on the server."
    return {"facebook": facebook, "linkedin": linkedin_readiness(workspace)}


def schedule_problem(delivery):
    """Same checks as the original mock dispatcher; returns a reason or None."""
    draft = delivery.draft
    if draft.status != Draft.Status.SCHEDULED:
        return "The draft is no longer scheduled."
    if delivery.revision != draft.approved_revision or delivery.revision != draft.revision:
        return "The draft changed after this revision was scheduled."
    if delivery.destination not in draft.destinations:
        return "This destination is no longer selected for the draft."
    return None


def approved_snapshot(delivery):
    snapshot = delivery.draft.snapshots.filter(number=delivery.revision).first()
    if snapshot is None or delivery.destination not in snapshot.destinations:
        return None, "This revision was not approved for this destination."
    if not ReviewDecision.objects.filter(snapshot=snapshot, outcome=ReviewDecision.Outcome.APPROVED).exists():
        return None, "This revision has no recorded approval."
    if not snapshot.preview_png:
        return None, "Rendered image missing. Render and approve a new revision."
    return snapshot, None


def exception_outcome(exc, platform):
    if getattr(exc, "status_code", None) in REJECTED_STATUS_CODES:
        return failed(f"Composio rejected the {platform} request before posting. Check the connection, then retry.")
    return uncertain(f"No confirmation from {platform}. Check the account before retrying; a retry may post twice.")


def send_facebook(workspace, snapshot):
    from .facebook_provider import (
        FacebookConfigurationError, FacebookProvider, FacebookProviderError, create_client, create_photo_post,
        create_upload_client, photo_post_reference, settings_for_workspace,
    )

    try:
        config = settings_for_workspace(workspace)
    except FacebookConfigurationError:
        return failed("Facebook publishing is not configured on the server.")
    if config is None:
        return failed("No Facebook Page is chosen for this project.")
    try:
        provider = FacebookProvider(config, create_client(config))
        state = provider.connection_status()
        if state != "active":
            return failed("The Facebook connection is not active. Reconnect it in Platforms, then retry.")
        if provider.verified_page() is None:
            return failed("The chosen Facebook Page is not available for posting. Choose it again in Platforms.")
    except FacebookProviderError:
        return retry_later("Could not verify the Facebook connection. Nothing was sent.")

    try:
        with TemporaryDirectory(prefix="studio-facebook-") as directory:
            image_path = Path(directory) / "approved.png"
            image_path.write_bytes(snapshot.preview_png)
            uploader = create_upload_client(config, directory)
            result = create_photo_post(uploader, config, image_path, snapshot.caption)
    except FacebookProviderError:
        return retry_later("Could not prepare the Facebook upload. Nothing was sent.")
    except Exception as exc:
        return exception_outcome(exc, "Facebook")
    if not isinstance(result, dict) or result.get("successful") is not True:
        return failed("Facebook rejected the post. Check the Page and its permissions, then retry.")
    post_id, url = photo_post_reference(result)
    return Outcome(Delivery.Status.PUBLISHED, external_id=post_id, post_url=url)


def send_linkedin(workspace, snapshot):
    from .live_api import (
        LinkedInTargetError, ProviderUnavailable, config, linkedin_post_reference, scheduled_linkedin_target,
        send_linkedin_post,
    )
    from .social_provider import ComposioUnavailable

    if LivePublication.objects.filter(snapshot=snapshot).exists():
        return failed("This revision was already sent to LinkedIn with Publish now.")
    settings = config()
    try:
        author, user_id, account_ref = scheduled_linkedin_target(workspace, settings)
    except LinkedInTargetError as exc:
        return failed(str(exc))
    except (ProviderUnavailable, ComposioUnavailable):
        return retry_later("Could not verify the LinkedIn connection. Nothing was sent.")
    try:
        result = send_linkedin_post(settings, user_id, account_ref, author, snapshot.caption, snapshot.preview_png)
    except ProviderUnavailable:
        return retry_later("The LinkedIn client is unavailable. Nothing was sent.")
    except Exception as exc:
        return exception_outcome(exc, "LinkedIn")
    if not isinstance(result, dict) or result.get("successful") is not True:
        return failed("LinkedIn rejected the post. Check the profile and its permissions, then retry.")
    post_id, url = linkedin_post_reference(result)
    return Outcome(Delivery.Status.PUBLISHED, external_id=post_id, post_url=url)


SENDERS = {"facebook": send_facebook, "linkedin": send_linkedin}


def deliver(delivery, live):
    problem = schedule_problem(delivery)
    if problem:
        return failed(problem)
    if not live:
        return Outcome(Delivery.Status.MOCK_PUBLISHED, external_id=f"mock-{delivery.destination}-{delivery.pk}")
    sender = SENDERS.get(delivery.destination)
    if sender is None:
        return failed("Scheduled publishing to this platform is not supported yet.")
    snapshot, problem = approved_snapshot(delivery)
    if problem:
        return failed(problem)
    return sender(delivery.draft.item.source.workspace, snapshot)


def record(delivery, outcome, now):
    """Write the outcome only while this worker still holds the claim."""
    fields = {"last_error": outcome.error[:300], "claimed_at": None}
    if outcome.status == RETRY_LATER:
        if delivery.attempts < MAX_VERIFY_ATTEMPTS:
            fields["status"] = Delivery.Status.SCHEDULED
        else:
            fields.update(status=Delivery.Status.FAILED, last_error=f"{outcome.error} Gave up after {delivery.attempts} attempts."[:300])
    else:
        fields["status"] = outcome.status
        if outcome.status in {Delivery.Status.PUBLISHED, Delivery.Status.MOCK_PUBLISHED}:
            fields.update(external_id=outcome.external_id[:120], post_url=outcome.post_url[:300], sent_at=now)
    Delivery.objects.filter(pk=delivery.pk, status=Delivery.Status.SENDING).update(**fields)
    return fields["status"]


def release_stale(now):
    """A worker that stopped mid-send may or may not have posted: mark it uncertain, never resend."""
    return Delivery.objects.filter(status=Delivery.Status.SENDING, claimed_at__lt=now - STALE_SENDING).update(
        status=Delivery.Status.UNCERTAIN, claimed_at=None,
        last_error="The worker stopped while sending. Check the account before retrying; a retry may post twice.",
    )


def publish_due(now=None, live=False, include_future=False):
    """Process every due scheduled delivery once. Returns {status: count} for this pass."""
    now = now or timezone.now()
    summary = {"stale": release_stale(now)}
    due = Delivery.objects.filter(status=Delivery.Status.SCHEDULED)
    if not include_future:
        due = due.filter(scheduled_at__lte=now)
    for pk in list(due.order_by("scheduled_at", "pk").values_list("pk", flat=True)):
        claimed = Delivery.objects.filter(pk=pk, status=Delivery.Status.SCHEDULED).update(
            status=Delivery.Status.SENDING, attempts=F("attempts") + 1, claimed_at=now,
        )
        if not claimed:
            continue  # Another worker took it.
        delivery = Delivery.objects.select_related("draft__item__source__workspace").get(pk=pk)
        try:
            outcome = deliver(delivery, live)
        except Exception:
            outcome = uncertain("Unexpected error while sending. Check the account before retrying.")
        status = record(delivery, outcome, timezone.now())
        summary[status] = summary.get(status, 0) + 1
    return summary


def format_summary(summary, live):
    parts = [f"{count} {status.replace('_', ' ')}" for status, count in summary.items() if count]
    mode = "live" if live else "simulated"
    return f"[{timezone.now():%Y-%m-%d %H:%M:%S}Z] {mode}: " + (", ".join(parts) if parts else "nothing due")
