#!/usr/bin/env python3
"""
Small web page for adding movies, shows and music from a phone.

Environment variables:
    APP_PASSWORD      required; the browser asks for it (any user name)
    MOVIES_DIR        movie library folder (default: ./library); the shows, other,
                      music and .review folders are created next to it
    PORT              default 8090
    JELLYFIN_URL      optional, with JELLYFIN_API_KEY: rescan after each movie
    JELLYFIN_API_KEY
    JELLYFIN_USER     optional, whose playlists to fill (default: first administrator)
"""

import base64
import hmac
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import music
import playlists
from add_movie import CATEGORIES, MovieError, add_movie, download, movie_name
from sources import SOURCES, SourceError, get_source

PAGE = Path(__file__).with_name("index.html")
MOVIES_DIR = Path(os.environ.get("MOVIES_DIR", "library")).resolve()
PASSWORD = os.environ.get("APP_PASSWORD", "")
LIBRARIES = {"movies": MOVIES_DIR, "shows": MOVIES_DIR.parent / "shows", "other": MOVIES_DIR.parent / "other"}
MUSIC_DIR = MOVIES_DIR.parent / "music"
REVIEW_DIR = MOVIES_DIR.parent / ".review"  # songs waiting for you to choose a match
MAX_UPLOAD = 2 * 1024 ** 3

JOBS = {}
JOB_IDS = itertools.count(1)
LOCK = threading.Lock()
SLOTS = threading.Semaphore(2)  # downloads running at once
ACTIVE = ("waiting", "downloading")
PLAYLIST_LOCK = threading.Lock()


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


def playlist_folders():
    """Music folders as Jellyfin sees them, with how many songs are on disk."""
    in_jellyfin = playlists.songs_by_folder(playlists.Jellyfin())
    on_disk = {}
    for folder in MUSIC_DIR.iterdir() if MUSIC_DIR.is_dir() else ():
        if folder.is_dir():
            on_disk[folder.name] = sum(1 for p in folder.rglob("*") if p.suffix.lower() in music.AUDIO_EXTENSIONS)
    return [{"name": name, "jellyfin": len(in_jellyfin.get(name, [])), "disk": on_disk.get(name, 0)}
            for name in sorted({*in_jellyfin, *on_disk}, key=str.lower)]


def download_music(job, on_line, on_start):
    with tempfile.TemporaryDirectory(dir=MOVIES_DIR.parent, prefix=".download-") as temp:
        download(job["source"], Path(temp), on_line, on_start)
        songs = sorted(p for p in Path(temp).rglob("*") if p.is_file() and p.suffix.lower() in music.AUDIO_EXTENSIONS)
        if not songs:
            raise MovieError("No music file found in the download")
        # A typed title or ID only makes sense for a single song
        single = len(songs) == 1
        for song in songs:
            music.queue_file(song, song.name, REVIEW_DIR, job["artist"],
                             job["title"] if single else "", job["mbid"] if single else "")
    return f"{len(songs)} waiting for you to choose a match"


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
            if job["category"] == "music":
                message = download_music(job, on_line, on_start)
            else:
                add_movie(job["source"], job["title"], job["year"], LIBRARIES[job["category"]], job["imdb_id"],
                          job["details"], on_line, on_start, job["category"], job["season"])
                message = rescan_jellyfin()
            job["state"], job["message"] = "done", message
        except Exception as error:
            job["state"] = "cancelled" if job["cancelled"] else "failed"
            job["message"] = "" if job["cancelled"] else str(error)


def start_job(job):
    job.update(id=next(JOB_IDS), state="waiting", message="", cancelled=False, process=None)
    JOBS[job["id"]] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job


def create_job(data):
    def text(key, limit=300):
        return str(data.get(key) or "").strip()[:limit]

    source = text("source", 8000)
    # Links only: a plain path here would let the page copy files off the server
    if not source.startswith(("http://", "https://", "magnet:?")):
        raise MovieError("Paste a magnet link or an http(s) link")
    category = text("category") or "movies"
    if category == "music":
        artist, title = text("artist"), text("title")
        name = " - ".join(part for part in (artist, title) if part) or "Music download"
        with LOCK:
            if any(j.get("source") == source and j["state"] in ACTIVE for j in JOBS.values()):
                raise MovieError("That is already in the queue")
            return start_job({"name": name, "category": category, "source": source,
                              "artist": artist, "title": title, "mbid": text("mbid")})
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
        return start_job({"name": name, "title": title, "year": year, "category": category, "season": season,
                          "imdb_id": imdb_id, "source": source, "details": details})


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
        url = urlsplit(self.path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        try:
            if url.path == "/":
                self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/api/jobs":
                jobs = [{k: j[k] for k in ("id", "name", "category", "state", "message")} for j in list(JOBS.values())]
                self.send(200, {"jobs": jobs[::-1], "free": shutil.disk_usage(MOVIES_DIR).free})
            elif url.path == "/api/review":
                self.send(200, {"songs": music.list_review(REVIEW_DIR)})
            elif url.path == "/api/sources":
                self.send(200, {"sources": [{"name": s.name, "label": s.label, "kinds": s.kinds}
                                            for s in SOURCES.values()]})
            elif url.path == "/api/playlists":
                self.send(200, {"folders": playlist_folders()})
            elif url.path in ("/api/search", "/api/files"):
                kind = query.get("kind", "")
                source = get_source(query.get("source", ""), kind)
                if url.path == "/api/search":
                    self.send(200, {"results": source.search(query.get("q", "")[:200], kind)})
                else:
                    self.send(200, {"files": source.files(query.get("id", ""), kind)})
            else:
                self.send(404, {"error": "Not found"})
        except (SourceError, playlists.PlaylistError) as error:
            self.send(502, {"error": str(error)})

    def do_PUT(self):
        """Receive one song as the raw request body."""
        if not self.authorised():
            return
        url = urlsplit(self.path)
        # Other websites cannot send this type here without permission (blocks CSRF)
        if url.path != "/api/upload" or self.headers.get("Content-Type") != "application/octet-stream":
            return self.send(404, {"error": "Not found"})
        try:
            name = Path(parse_qs(url.query).get("name", [""])[0].replace("\\", "/")).name[-200:]
            suffix = Path(name).suffix.lower()
            if suffix not in music.AUDIO_EXTENSIONS:
                raise MovieError("Supported formats: " + ", ".join(sorted(music.AUDIO_EXTENSIONS)))
            remaining = int(self.headers.get("Content-Length", 0))
            if not 0 < remaining <= MAX_UPLOAD:
                raise MovieError("The file is empty or too large")
            if remaining > shutil.disk_usage(MOVIES_DIR).free:
                raise MovieError("Not enough free space")
            with tempfile.TemporaryDirectory(dir=MOVIES_DIR.parent, prefix=".download-") as temp:
                path = Path(temp) / ("upload" + suffix)
                with path.open("wb") as output:
                    while remaining:
                        chunk = self.rfile.read(min(remaining, 1 << 20))
                        if not chunk:
                            raise MovieError("The upload was interrupted")
                        output.write(chunk)
                        remaining -= len(chunk)
                self.send(201, {"id": music.queue_file(path, name, REVIEW_DIR)})
        except (MovieError, ValueError, OSError) as error:
            self.close_connection = True
            self.send(400, {"error": str(error)})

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
            elif self.path == "/api/music/search":
                music.item_folder(REVIEW_DIR, data.get("id"))
                terms = (str(data.get(key) or "").strip()[:300] for key in ("artist", "title", "mbid"))
                music.find_matches(REVIEW_DIR, data["id"], *terms)
                self.send(200, {})
            elif self.path == "/api/music/choose":
                manual = data.get("manual") if isinstance(data.get("manual"), dict) else None
                target = music.approve(REVIEW_DIR, MUSIC_DIR, data.get("id"), data.get("index"), manual)
                self.send(200, {"saved": target.relative_to(MUSIC_DIR).as_posix(), "message": rescan_jellyfin()})
            elif self.path == "/api/playlists/sync":
                names = data.get("folders")
                if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
                    raise MovieError("Choose at least one folder")
                with PLAYLIST_LOCK:
                    results = playlists.sync(playlists.Jellyfin(), names, bool(data.get("dry_run")))
                self.send(200, {"results": [{**r, "text": playlists.describe(r)} for r in results]})
            elif self.path == "/api/music/discard":
                music.discard(REVIEW_DIR, data.get("id"))
                self.send(200, {})
            else:
                self.send(404, {"error": "Not found"})
        except (MovieError, playlists.PlaylistError, ValueError, TypeError, OSError) as error:
            self.send(400, {"error": str(error)})


def main():
    if not PASSWORD:
        sys.exit("Set the APP_PASSWORD environment variable first")
    for folder in (*LIBRARIES.values(), MUSIC_DIR, REVIEW_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    # Remove partial downloads left behind by a restart
    for leftover in MOVIES_DIR.parent.glob(".download-*"):
        shutil.rmtree(leftover, ignore_errors=True)
    port = int(os.environ.get("PORT", "8090"))
    print(f"Add-movie page on port {port}, saving to {MOVIES_DIR}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
