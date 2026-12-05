"""
A tiny Alertmanager webhook receiver that prints one line per alert.

Stands in for Slack/e-mail in the local stack so the whole alert path can be watched
with `docker compose logs -f alert-sink`. Standard library only.
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def format_alerts(payload: dict, channel: str) -> list[str]:
    lines = []
    for alert in payload.get("alerts", []):
        labels = alert.get("labels", {})
        status = alert.get("status", payload.get("status", "?")).upper()
        summary = alert.get("annotations", {}).get("summary", "")
        lines.append(
            f"[{channel}] {status:8} {labels.get('alertname', '?')} ({labels.get('severity', '-')}): {summary}"
        )
    return lines


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        url = urlparse(self.path)
        if url.path != "/alerts":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            self.send_error(400, "invalid JSON")
            return
        channel = parse_qs(url.query).get("channel", ["default"])[0]
        for line in format_alerts(payload, channel):
            print(line, flush=True)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args: object) -> None:  # silence per-request access logs
        pass


def main() -> None:
    port = int(os.environ.get("PORT", "9099"))
    print(f"alert-sink listening on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
