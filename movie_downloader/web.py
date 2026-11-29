#!/usr/bin/env python3
"""
Small web page for adding movies from a phone. Standard library only.

Environment variables:
    APP_PASSWORD      required; the browser asks for it (any user name)
    MOVIES_DIR        movie library folder (default: ./library); the shows and
                      other folders are created next to it
    PORT              default 8090
    JELLYFIN_URL      optional, with JELLYFIN_API_KEY: rescan after each movie
    JELLYFIN_API_KEY
"""

import base64
import hmac
import itertools
import json
import os
import re
import shutil
import sys
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from add_movie import CATEGORIES, MovieError, add_movie, movie_name

PAGE = Path(__file__).with_name("index.html")
MOVIES_DIR = Path(os.environ.get("MOVIES_DIR", "library")).resolve()
PASSWORD = os.environ.get("APP_PASSWORD", "")
LIBRARIES = {"movies": MOVIES_DIR, "shows": MOVIES_DIR.parent / "shows", "other": MOVIES_DIR.parent / "other"}

JOBS = {}
JOB_IDS = itertools.count(1)
LOCK = threading.Lock()
SLOTS = threading.Semaphore(2)  # downloads running at once
ACTIVE = ("waiting", "downloading")


def rescan_jellyfin():
    url, key = os.environ.get("JELLYFIN_URL"), os.environ.get("JELLYFIN_API_KEY")
    if not (url and key):
        return "Done. Jellyfin will show it after a library scan."
    try:
        request = Request(f"{url.rstrip('/')}/Library/Refresh", method="POST",
                          headers={"Authorization": f'MediaBrowser Token="{key}"'})
        urlopen(request, timeout=15).close()
        return "Done. Jellyfin is scanning."
    except OSError as error:
        return f"Done, but the Jellyfin scan request failed: {error}"


def run_job(job):
    def on_line(line):
        progress = re.search(r"\[#\w+ (.+?)\]", line)
        if progress:
            job["message"] = progress.group(1)

    def on_start(process):
        job["process"] = process
        if job["cancelled"]:
            process.terminate()

    with SLOTS:
        try:
            if job["cancelled"]:
                raise MovieError("Cancelled")
            job["state"] = "downloading"
            add_movie(job["source"], job["title"], job["year"], LIBRARIES[job["category"]], job["imdb_id"],
                      job["details"], on_line, on_start, job["category"], job["season"])
            job["state"], job["message"] = "done", rescan_jellyfin()
        except Exception as error:
            job["state"] = "cancelled" if job["cancelled"] else "failed"
            job["message"] = "" if job["cancelled"] else str(error)


def create_job(data):
    def text(key, limit=300):
        return str(data.get(key) or "").strip()[:limit]

    source = text("source", 8000)
    # Links only: a plain path here would let the page copy files off the server
    if not source.startswith(("http://", "https://", "magnet:?")):
        raise MovieError("Paste a magnet link or an http(s) link")
    category = text("category") or "movies"
    if category not in CATEGORIES:
        raise MovieError("Unknown category")
    title = text("title")
    year = None
    if text("year") or category != "other":
        try:
            year = int(text("year"))
        except ValueError:
            raise MovieError("Enter the release year")
        if not 1880 <= year <= date.today().year + 1:
            raise MovieError("That year looks wrong")
    try:
        season = int(text("season") or 1)
    except ValueError:
        raise MovieError("The season must be a number")
    if not 0 <= season <= 99:
        raise MovieError("The season must be between 0 and 99")
    imdb_id = text("imdb_id")
    if imdb_id and not re.fullmatch(r"tt\d{7,10}", imdb_id):
        raise MovieError("An IMDb ID looks like tt1375666")
    name = movie_name(title, year, imdb_id)
    details = {key: text(key, 4000) for key in ("plot", "genre", "cast", "studio")}

    with LOCK:
        # Several downloads may feed one show, but never the same link twice
        if any(j["state"] in ACTIVE and j["category"] == category and j["name"] == name
               and (category != "shows" or j["source"] == source) for j in JOBS.values()):
            raise MovieError("That is already in the queue")
        if category != "shows" and (LIBRARIES[category] / name).exists():
            raise MovieError("That is already in the library")
        job = {"id": next(JOB_IDS), "name": name, "title": title, "year": year,
               "category": category, "season": season,
               "imdb_id": imdb_id, "source": source, "details": details,
               "state": "waiting", "message": "", "cancelled": False, "process": None}
        JOBS[job["id"]] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job


def cancel_job(job_id):
    job = JOBS.get(job_id)
    if not job or job["state"] not in ACTIVE:
        raise MovieError("Nothing to cancel")
    job["cancelled"] = True
    if job["process"]:
        job["process"].terminate()


class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def log_message(self, *_args):
        pass

    def send(self, status, body, content_type="application/json", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def authorised(self):
        try:
            scheme, value = self.headers.get("Authorization", "").split(" ", 1)
            given = base64.b64decode(value).split(b":", 1)[1]
        except (ValueError, IndexError):
            scheme, given = "", b""
        if scheme == "Basic" and hmac.compare_digest(given, PASSWORD.encode()):
            return True
        self.send(401, {"error": "Password required"},
                  headers=[("WWW-Authenticate", 'Basic realm="Add media", charset="UTF-8"')])
        return False

    def do_GET(self):
        if not self.authorised():
            return
        if self.path == "/":
            self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/jobs":
            MOVIES_DIR.mkdir(parents=True, exist_ok=True)
            jobs = [{k: j[k] for k in ("id", "name", "category", "state", "message")} for j in list(JOBS.values())]
            self.send(200, {"jobs": jobs[::-1], "free": shutil.disk_usage(MOVIES_DIR).free})
        else:
            self.send(404, {"error": "Not found"})

    def do_POST(self):
        if not self.authorised():
            return
        # Other websites cannot send JSON here without permission (blocks CSRF)
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.send(415, {"error": "JSON only"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 100_000:
                raise MovieError("Bad request size")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise MovieError("Bad request")
            if self.path == "/api/jobs":
                self.send(201, {"id": create_job(data)["id"]})
            elif self.path == "/api/cancel":
                cancel_job(data.get("id"))
                self.send(200, {})
            else:
                self.send(404, {"error": "Not found"})
        except (MovieError, ValueError, TypeError) as error:
            self.send(400, {"error": str(error)})


def main():
    if not PASSWORD:
        sys.exit("Set the APP_PASSWORD environment variable first")
    for folder in LIBRARIES.values():
        folder.mkdir(parents=True, exist_ok=True)
    # Remove partial downloads left behind by a restart
    for leftover in MOVIES_DIR.parent.glob(".download-*"):
        shutil.rmtree(leftover, ignore_errors=True)
    port = int(os.environ.get("PORT", "8090"))
    print(f"Add-movie page on port {port}, saving to {MOVIES_DIR}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
