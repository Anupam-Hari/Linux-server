#!/usr/bin/env python3
"""
Movie library server: serves the site and provides the admin API.
Standard library only (Python 3.8+).

Environment variables:
    ADMIN_PASSWORD  password for the admin page (default: changeme)
    HOST            address to listen on (default: 0.0.0.0, all interfaces)
    PORT            port to listen on (default: 8000)
"""

import hmac
import json
import os
import re
import tempfile
import threading
from datetime import date
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PASSWORD = "changeme"

# Only these are readable over HTTP. server.py, tests, docs etc. stay private.
PUBLIC_FILES = {"index.html", "admin.html", "data/movies.json"}
PUBLIC_DIRS = {"css", "js", "media"}

UPLOAD_TYPES = {
    "video": ("videos", {".mp4", ".webm", ".ogg"}),
    "thumbnail": ("thumbnails", {".jpg", ".jpeg", ".png", ".webp"}),
}
TEXT_FIELDS = ("title", "description", "studio", "category")
FIELD_DEFAULTS = {"studio": "Unknown Studio", "category": "General"}
MAX_FIELD_BYTES = 64 * 1024
CHUNK = 1024 * 1024

# Guards every read-modify-write of movies.json
DATA_LOCK = threading.Lock()


class RequestError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def load_movies(root):
    try:
        with open(root / "data" / "movies.json", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def save_movies(root, movies):
    """Write to a temp file then rename, so a crash cannot leave half a file."""
    data_dir = root / "data"
    data_dir.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=data_dir, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(movies, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, data_dir / "movies.json")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def next_id(movies):
    numbers = [int(m.group(1)) for m in
               (re.fullmatch(r"mov_(\d+)", movie.get("id", "")) for movie in movies) if m]
    return f"mov_{max(numbers, default=0) + 1:03d}"


def split_cast(value):
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        raise RequestError("cast must be a list or comma-separated text")
    return [str(name).strip() for name in value if str(name).strip()]


def safe_filename(name):
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(name)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:60] or "file"
    return stem, ext.lower()


class MultipartReader:
    """Streams multipart/form-data so large videos never sit in memory."""

    def __init__(self, stream, length, boundary):
        self.stream = stream
        self.remaining = length
        self.delimiter = b"\r\n--" + boundary
        # The first boundary has no leading CRLF; add one so all match alike.
        self.buffer = b"\r\n"

    def _fill(self):
        data = self.stream.read(min(CHUNK, self.remaining)) if self.remaining else b""
        if not data:
            raise RequestError("Upload was cut off or is malformed")
        self.remaining -= len(data)
        self.buffer += data

    def _copy_until(self, marker, write):
        while True:
            index = self.buffer.find(marker)
            if index >= 0:
                write(self.buffer[:index])
                self.buffer = self.buffer[index + len(marker):]
                return
            # Keep a tail in case the marker is split across two reads
            safe = len(self.buffer) - len(marker) + 1
            if safe > 0:
                write(self.buffer[:safe])
                self.buffer = self.buffer[safe:]
            self._fill()

    def parts(self):
        """Yield (name, filename, copy_to) for each part; call copy_to(write) once."""
        self._copy_until(self.delimiter, lambda _data: None)
        while True:
            while len(self.buffer) < 2:
                self._fill()
            if self.buffer.startswith(b"--"):
                return
            headers = BytesIO()

            def collect(data):
                headers.write(data)
                if headers.tell() > MAX_FIELD_BYTES:
                    raise RequestError("Part headers too large")

            self._copy_until(b"\r\n\r\n", collect)
            text = headers.getvalue().decode("utf-8", "replace")
            name = re.search(r'[;\s]name="([^"]*)"', text)
            filename = re.search(r'[;\s]filename="([^"]*)"', text)
            if not name:
                raise RequestError("Malformed upload")
            yield (name.group(1), filename.group(1) if filename else None,
                   partial(self._copy_until, self.delimiter))


class MovieHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".css": "text/css",
        ".json": "application/json",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".webp": "image/webp",
    }
    timeout = 120

    def __init__(self, *args, root, password, **kwargs):
        self.root = Path(root).resolve()
        self.password = password
        self.range_left = None
        super().__init__(*args, directory=str(self.root), **kwargs)

    # ---------- static files ----------

    def public_path(self):
        """Return the file this URL may read, or None."""
        path = unquote(urlsplit(self.path).path)
        if "\\" in path or "\0" in path:
            return None
        parts = [p for p in path.split("/") if p]
        if not parts:
            parts = ["index.html"]
        if any(p.startswith(".") for p in parts):
            return None
        if "/".join(parts) not in PUBLIC_FILES and not (
                len(parts) > 1 and parts[0] in PUBLIC_DIRS):
            return None
        target = self.root.joinpath(*parts)
        return target if target.is_file() else None

    def send_head(self):
        self.range_left = None
        if urlsplit(self.path).path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            return BytesIO(b"OK")

        target = self.public_path()
        if target is None:
            self.send_error(404, "Not found")
            return None
        try:
            f = open(target, "rb")
        except OSError:
            self.send_error(404, "Not found")
            return None

        size = os.fstat(f.fileno()).st_size
        start, end, status = 0, size - 1, 200
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
        if match and any(match.groups()):
            first, last = match.groups()
            if first:
                start = int(first)
                end = min(int(last), size - 1) if last else size - 1
            else:  # "bytes=-500" means the final 500 bytes
                start = max(size - int(last), 0)
            if start >= size or start > end:
                f.close()
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            status = 206

        self.send_response(status)
        self.send_header("Content-Type", self.guess_type(str(target)))
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if target.suffix in (".json", ".html", ".js", ".css"):
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        f.seek(start)
        self.range_left = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        try:
            if self.range_left is None:
                super().copyfile(source, outputfile)
                return
            left = self.range_left
            while left > 0:
                data = source.read(min(CHUNK, left))
                if not data:
                    break
                outputfile.write(data)
                left -= len(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # normal when the viewer seeks or closes the player

    # ---------- API ----------

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self, action):
        try:
            expected = f"Bearer {self.password}".encode()
            # Headers arrive decoded as Latin-1; this recovers the raw bytes
            given = self.headers.get("Authorization", "").encode("latin-1", "replace")
            if not hmac.compare_digest(given, expected):
                raise RequestError("Wrong or missing password", 401)
            action()
        except RequestError as error:
            self.close_connection = True
            self.send_json({"error": str(error)}, error.status)
        except Exception as error:  # report instead of dropping the connection
            self.log_error("%r", error)
            self.close_connection = True
            self.send_json({"error": "Server error, see the server log"}, 500)

    def movie_id_from_path(self):
        match = re.fullmatch(r"/api/movies/([A-Za-z0-9_-]+)", urlsplit(self.path).path)
        if not match:
            raise RequestError("Not found", 404)
        return match.group(1)

    def content_length(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise RequestError("Content-Length required", 411)
        if length <= 0:
            raise RequestError("Empty request")
        return length

    def do_POST(self):
        def action():
            path = urlsplit(self.path).path
            if path == "/api/auth":
                self.send_json({"ok": True})
            elif path == "/api/movies":
                self.create_movie()
            else:
                raise RequestError("Not found", 404)
        self.handle_api(action)

    def do_PUT(self):
        self.handle_api(lambda: self.update_movie(self.movie_id_from_path()))

    def do_DELETE(self):
        self.handle_api(lambda: self.delete_movie(self.movie_id_from_path()))

    def create_movie(self):
        content_type = self.headers.get("Content-Type", "")
        boundary = re.search(r'boundary="?([^";]+)"?', content_type)
        if not content_type.startswith("multipart/form-data") or not boundary:
            raise RequestError("Expected multipart/form-data")
        reader = MultipartReader(self.rfile, self.content_length(), boundary.group(1).encode())

        fields, uploads, temp_files, saved = {}, {}, [], []
        try:
            for name, filename, copy_to in reader.parts():
                if filename is None:
                    value = BytesIO()

                    def collect(data, value=value):
                        value.write(data)
                        if value.tell() > MAX_FIELD_BYTES:
                            raise RequestError("Text field too large")

                    copy_to(collect)
                    fields[name] = value.getvalue().decode("utf-8", "replace").strip()
                    continue

                if name not in UPLOAD_TYPES or name in uploads or not filename:
                    raise RequestError("Unexpected or empty file field")
                folder, extensions = UPLOAD_TYPES[name]
                stem, ext = safe_filename(filename)
                if ext not in extensions:
                    raise RequestError(f"{name} must be one of: {', '.join(sorted(extensions))}")
                directory = self.root / "media" / folder
                directory.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(dir=directory, prefix=".upload-")
                temp_files.append(tmp)
                with os.fdopen(fd, "wb") as out:
                    copy_to(out.write)
                    if out.tell() == 0:
                        raise RequestError(f"{name} file is empty")
                uploads[name] = (directory, folder, stem, ext, tmp)

            if not fields.get("title"):
                raise RequestError("Title is required")
            if set(uploads) != set(UPLOAD_TYPES):
                raise RequestError("Both a video and a thumbnail are required")

            with DATA_LOCK:
                movies = load_movies(self.root)
                movie = {"id": next_id(movies)}
                for field in TEXT_FIELDS:
                    movie[field] = fields.get(field) or FIELD_DEFAULTS.get(field, "")
                movie["cast"] = split_cast(fields.get("cast", ""))
                for name in ("thumbnail", "video"):
                    directory, folder, stem, ext, tmp = uploads[name]
                    final = directory / f"{movie['id']}_{stem}{ext}"
                    number = 1
                    while final.exists():
                        number += 1
                        final = directory / f"{movie['id']}_{stem}_{number}{ext}"
                    os.chmod(tmp, 0o644)
                    os.replace(tmp, final)
                    saved.append(final)
                    movie[name] = f"./media/{folder}/{final.name}"
                movie["addedAt"] = date.today().isoformat()
                save_movies(self.root, movies + [movie])
            saved.clear()
        finally:
            for path in temp_files + saved:
                if os.path.exists(path):
                    os.remove(path)

        self.send_json(movie, 201)

    def update_movie(self, movie_id):
        length = self.content_length()
        if length > MAX_FIELD_BYTES:
            raise RequestError("Request too large", 413)
        try:
            updates = json.loads(self.rfile.read(length))
        except ValueError:
            raise RequestError("Body must be JSON")
        if not isinstance(updates, dict):
            raise RequestError("Body must be a JSON object")

        clean = {}
        for field in TEXT_FIELDS:
            if field in updates:
                value = str(updates[field]).strip()
                if field == "title" and not value:
                    raise RequestError("Title is required")
                clean[field] = value or FIELD_DEFAULTS.get(field, "")
        if "cast" in updates:
            clean["cast"] = split_cast(updates["cast"])

        with DATA_LOCK:
            movies = load_movies(self.root)
            movie = next((m for m in movies if m.get("id") == movie_id), None)
            if movie is None:
                raise RequestError("Movie not found", 404)
            movie.update(clean)
            save_movies(self.root, movies)
        self.send_json(movie)

    def delete_movie(self, movie_id):
        with DATA_LOCK:
            movies = load_movies(self.root)
            removed = next((m for m in movies if m.get("id") == movie_id), None)
            if removed is None:
                raise RequestError("Movie not found", 404)
            remaining = [m for m in movies if m is not removed]
            save_movies(self.root, remaining)

        # Remove media only if no other movie still points at it
        in_use = {m.get(key) for m in remaining for key in UPLOAD_TYPES}
        media = (self.root / "media").resolve()
        for key in UPLOAD_TYPES:
            relative = removed.get(key)
            if not relative or relative in in_use:
                continue
            target = (self.root / relative).resolve()
            if media in target.parents and target.is_file():
                try:
                    target.unlink()
                except OSError as error:  # e.g. Windows, file still streaming
                    self.log_error("Could not delete %s: %s", target, error)
        self.send_json({"message": "Movie deleted"})


def make_server(host="0.0.0.0", port=8000, root=BASE_DIR, password=DEFAULT_PASSWORD):
    handler = partial(MovieHandler, root=root, password=password)
    return ThreadingHTTPServer((host, port), handler)


if __name__ == "__main__":
    password = os.environ.get("ADMIN_PASSWORD") or DEFAULT_PASSWORD
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    server = make_server(host, port, password=password)
    print(f"Movie Library running on http://localhost:{port} (listening on {host})")
    if password == DEFAULT_PASSWORD:
        print("WARNING: using the default password. Set the ADMIN_PASSWORD environment variable.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
