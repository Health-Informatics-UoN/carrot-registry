"""The CR import worker.

Phase 0: only serves /health and waits for SIGTERM, so the uat worker app
starts and stays healthy. Phase 2 adds the import loop (claim jobs with
SELECT ... FOR UPDATE SKIP LOCKED, wake on LISTEN cr_import); see
migration-plan.md, section 4.
"""

import logging
import signal
import threading

from django.conf import settings
from django.core.management.base import BaseCommand

from health.server import start_health_server

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run the CR import worker."

    def add_arguments(self, parser):
        parser.add_argument(
            "--port",
            type=int,
            default=settings.WORKER_HEALTH_PORT,
            help="Port for the /health endpoint (default: WORKER_HEALTH_PORT or WEBSITES_PORT).",
        )

    def handle(self, *args, port: int, **options):
        stop = threading.Event()

        def request_stop(signum, frame):
            logger.info("received signal %s, stopping", signum)
            stop.set()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)

        server = start_health_server(port)
        logger.info("import worker started; /health on port %s", port)
        try:
            self.run(stop)
        finally:
            server.shutdown()
            logger.info("import worker stopped")

    def run(self, stop: threading.Event) -> None:
        # No jobs to process yet (phase 2). Wait until asked to stop.
        stop.wait()
