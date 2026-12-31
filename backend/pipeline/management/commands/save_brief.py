import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException

from pipeline.briefs import BriefSerializer, apply_brief, brief_data, save_brief
from pipeline.briefs_cli import local_workspace
from pipeline.models import SourceItem


MAX_INPUT_BYTES = 64 * 1024


class Command(BaseCommand):
    help = "Validate and save a content brief for one source item; --apply also writes it into the draft (local demo only)."
    stealth_options = ("stdin",)

    def add_arguments(self, parser):
        parser.add_argument("--workspace", required=True, help="Workspace slug.")
        parser.add_argument("--item", required=True, type=int, help="Source item id.")
        parser.add_argument("--file", default="-", help="Brief JSON file, or - for stdin (default).")
        parser.add_argument("--prepared-by", dest="prepared_by", help="Overrides prepared_by in the JSON.")
        parser.add_argument("--apply", action="store_true", help="Create the draft or add a new draft revision.")

    def read_input(self, options):
        if options["file"] == "-":
            text = options.get("stdin", sys.stdin).read(MAX_INPUT_BYTES + 1)
        else:
            try:
                text = Path(options["file"]).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise CommandError(f"Could not read {options['file']}: {exc}") from None
        if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
            raise CommandError("Brief input exceeds 64 KB.")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CommandError(f"Brief input is not valid JSON: {exc}") from None
        if not isinstance(data, dict):
            raise CommandError("Brief input must be a JSON object.")
        return data

    def handle(self, *args, **options):
        workspace = local_workspace(options["workspace"])
        item = SourceItem.objects.select_related("source").filter(
            pk=options["item"], source__workspace=workspace,
        ).first()
        if item is None:
            raise CommandError(f"Item {options['item']} is not in workspace {workspace.slug!r}.")
        data = self.read_input(options)
        data.setdefault("prepared_by", "claude-code")
        if options["prepared_by"]:
            data["prepared_by"] = options["prepared_by"]
        serializer = BriefSerializer(data=data)
        if not serializer.is_valid():
            self.stderr.write(json.dumps(serializer.errors, ensure_ascii=False, indent=2))
            raise CommandError("The brief is invalid; nothing was saved.")

        draft_id = None
        try:
            with transaction.atomic():
                brief = save_brief(item, serializer.validated_data)
                if options["apply"]:
                    draft, _ = apply_brief(workspace, item)
                    draft_id = draft.pk
        except APIException as exc:
            raise CommandError(f"Nothing was saved: {exc.detail}") from None
        if not options["apply"]:
            draft_id = getattr(getattr(item, "draft", None), "pk", None)
        self.stdout.write(json.dumps({"item": item.pk, "brief": brief_data(brief), "draft_id": draft_id}, ensure_ascii=False, indent=2))
