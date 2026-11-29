"""`layz web`: the runs' reports in a browser, on port 8003 (http://HOST:8003/), from the clone
whose results/ holds them.

Each `layz run designs/NAME` writes its report as files, results/NAME/report.html (layz.web.report):
a page that needs nothing else, so this only serves the results folder as it is (to a machine that
cannot open the files themselves), with a first page that lists the runs.

    /                      the runs: a link to each results/NAME/report.html
    /NAME/...              the run's files (report.html, its figures, tables, logs)
"""

from __future__ import annotations

import json
from html import escape
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8003
RESULTS = Path("results")


def index() -> str:
    """The first page: every run with a report, its last run's start and each step's status."""
    rows = []
    for page in sorted(RESULTS.glob("*/report.html")):
        run = json.loads((page.parent / "run.json").read_text()) if (page.parent / "run.json").is_file() else {}
        steps = ", ".join(f"{t['name']} {t['status']}" for t in run.get("targets", []) if t)
        rows.append(f'<tr><td><a href="{escape(page.parent.name, quote=True)}/report.html">{escape(page.parent.name)}</a></td><td>{escape(run.get("started", ""))}</td><td>{escape(steps)}</td></tr>')
    body = f"<table><tr><th>run</th><th>started</th><th>steps</th></tr>{''.join(rows)}</table>" if rows else "<p>no reports yet: layz run designs/NAME writes results/NAME/report.html</p>"
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="light dark"><title>layz runs</title><style>body {{ max-width: 90rem; margin: 0 auto; padding: 0 1rem 2rem; }} th, td {{ text-align: left; padding: .2em 1em .2em 0; }}</style></head><body><h1>layz runs</h1>{body}</body></html>\n'


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(RESULTS), **kwargs)

    def log_message(self, *args):  # quiet
        pass

    def end_headers(self):  # a new run's report shows at the next reload
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            body = index().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        return super().do_GET()


def main() -> int:
    server = ThreadingHTTPServer(("", PORT), Handler)
    print(f"layz web: http://localhost:{PORT}/ (the reports in {RESULTS.resolve()}); Ctrl-C stops it", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
