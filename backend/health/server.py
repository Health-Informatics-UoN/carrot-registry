"""A tiny HTTP server for processes that aren't Django web servers.

App Service restarts a container that doesn't answer HTTP on WEBSITES_PORT,
so the import worker runs this in a background thread.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from health.views import version_info


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.rstrip("/") != "/health":
            self.send_error(404)
            return
        body = json.dumps({"status": "ok", **version_info()}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # App Service polls often; don't flood the logs.


def start_health_server(port: int, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    """Start serving /health in a daemon thread and return the server.
    Call .shutdown() on it to stop."""
    server = ThreadingHTTPServer((host, port), _HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
