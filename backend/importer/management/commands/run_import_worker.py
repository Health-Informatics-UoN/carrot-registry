"""
The CR import worker: runs the import jobs the API queues (see
importer/worker.py), and serves /health for App Service.
"""

import logging
import signal
import threading

from django.conf import settings
from django.core.management.base import BaseCommand
from health.server import start_health_server

from importer.worker import Worker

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
        Worker().run(stop)
