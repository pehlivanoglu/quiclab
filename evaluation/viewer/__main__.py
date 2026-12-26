"""Look at the results of a campaign and at single runs in the browser, and score a campaign with a button.

    .venv/bin/python -m evaluation.viewer [--runs-dir .runs] [--port 8770]

It changes no recording and deletes nothing; scoring writes the same files as `python -m evaluation.campaign`.
Page and charts are taken from the experiment inspector of Sextant (moqlab/dashboard); its licence is in LICENSE-sextant.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import signal
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from evaluation.viewer import data
from evaluation.viewer.job import Busy, Job

HERE = Path(__file__).resolve().parent
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def answer(root: Path, path: str, q: dict[str, str]):
    """(content type, body) of a request"""
    if path in PAGES:
        name, kind = PAGES[path]
        return kind, (HERE / name).read_bytes()
    try:
        if path == "/api/campaigns":
            return "json", {"folder": str(root), "campaigns": data.campaigns(root)}
        if path == "/api/results":
            return "json", data.results(root, q["campaign"])
        if path == "/api/run":
            return "json", data.run_info(root, q["campaign"], q["run"])
        if path == "/api/groups":
            return "json", data.run_groups(root, q["campaign"], q["run"], q["method"])
        if path == "/api/charts":
            start, end = float(q["from"]), float(q["to"])
            if not (math.isfinite(start) and math.isfinite(end) and start <= end):
                raise ValueError
            clients = set(q["clients"].split(",")) if "clients" in q else None
            return "json", data.charts(root, q["campaign"], q["run"], [k for k in q["keys"].split(",") if k], start, end, clients)
        if path == "/api/log":
            return "text/plain", data.log(root, q["campaign"], q["run"], q["file"]).encode()
        if path == "/api/csv":
            return "text/csv", data.result_file(root, q["campaign"], q["file"])
    except (KeyError, ValueError) as e:
        if isinstance(e, KeyError) and e.args and e.args[0] in ("campaign", "run", "method", "from", "to", "keys", "file") and e.args[0] not in q:
            raise data.NotFound(f"{e.args[0]} is missing") from None
        if path == "/api/charts" and not isinstance(e, KeyError):
            raise data.NotFound("bad time window") from None
        raise
    raise data.NotFound("no such page")


class Handler(BaseHTTPRequestHandler):
    root: Path
    job: Job

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if url.path == "/api/score":
            self.reply(lambda: ("json", self.job.status()))
        else:
            self.reply(lambda: answer(self.root, url.path, q))

    def do_POST(self):  # noqa: N802
        url = urlparse(self.path)

        def work():
            # another web page must not be able to press the button: browsers send this header only from our own page
            if url.path != "/api/score" or self.headers.get("X-Quiclab") != "score":
                raise data.NotFound("no such page")
            return "json", self.job.start(self.root, parse_qs(url.query).get("campaign", [""])[-1])
        self.reply(work)

    def reply(self, work) -> None:
        status = 200
        try:
            kind, body = work()
        except Busy as e:
            status, kind, body = 409, "json", {"error": str(e)}
        except data.NotFound as e:
            status, kind, body = 404, "json", {"error": str(e)}
        except Exception as e:  # noqa: BLE001  shown in the page, and in full here
            traceback.print_exc()
            status, kind, body = 500, "json", {"error": f"{type(e).__name__}: {e}"}
        if kind == "json":
            kind, body = "application/json", json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        if len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 3)
            self.send_header("Content-Encoding", "gzip")
        if kind == "text/csv":
            self.send_header("Content-Disposition", "attachment")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass                                                 # the browser left the page

    def log_message(self, *args):
        pass


def server(root: Path, host: str = "127.0.0.1", port: int = 8770) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), type("RunsHandler", (Handler,), {"root": Path(root).resolve(), "job": Job()}))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs-dir", type=Path, default=Path(".runs"))
    ap.add_argument("--host", default="127.0.0.1", help="only this computer by default")
    ap.add_argument("--port", type=int, default=8770)
    a = ap.parse_args()
    s = server(a.runs_dir, a.host, a.port)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))        # so that a scoring ends with the viewer
    print(f"http://{a.host}:{s.server_address[1]}  ({a.runs_dir.resolve()})   Ctrl+C ends it", flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        s.RequestHandlerClass.job.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
