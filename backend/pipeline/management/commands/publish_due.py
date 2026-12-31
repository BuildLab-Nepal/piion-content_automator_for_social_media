import time

from django.core.management.base import BaseCommand

from pipeline.publisher import format_summary, live_publishing_enabled, publish_due


class Command(BaseCommand):
    help = (
        "Send scheduled deliveries that are due. Simulated unless SOCIAL_STUDIO_LIVE_PUBLISH=1 "
        "(environment, or env/local.env in demo mode); the setting is re-read on every pass."
    )

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep running until interrupted (Ctrl+C).")
        parser.add_argument("--once", action="store_true", help="Run a single pass (the default).")
        parser.add_argument("--interval", type=int, default=60, help="Seconds between passes with --loop (minimum 5).")

    def handle(self, *args, **options):
        interval = max(5, options["interval"])
        loop = options["loop"] and not options["once"]
        try:
            while True:
                live = live_publishing_enabled()
                summary = publish_due(live=live)
                self.stdout.write(format_summary(summary, live))
                if not loop:
                    return
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write("Stopped.")
