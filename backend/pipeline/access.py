from django.db.models import Case, CharField, OuterRef, Subquery, Value, When
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from .models import Workspace, WorkspaceMember


OWNER = "owner"
EDIT_ROLES = {OWNER, WorkspaceMember.Role.EDITOR}
REVIEW_ROLES = {OWNER, WorkspaceMember.Role.REVIEWER}
OWNER_ROLES = {OWNER}


def accessible_workspaces(user):
    membership = WorkspaceMember.objects.filter(workspace_id=OuterRef("pk"), user=user)
    return Workspace.objects.annotate(
        role=Case(
            When(owner=user, then=Value(OWNER)),
            default=Subquery(membership.values("role")),
            output_field=CharField(),
        ),
    ).filter(role__isnull=False)


def workspace_for(request, workspace_id, *, roles=None):
    workspace = get_object_or_404(accessible_workspaces(request.user), pk=workspace_id)
    if roles is not None and workspace.role not in roles:
        raise PermissionDenied("Your workspace role does not allow this action.")
    return workspace
