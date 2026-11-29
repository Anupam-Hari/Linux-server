"""HTTP tests for server.py, run against a throwaway copy of the data."""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

PASSWORD = "pässword"
BOUNDARY = "----testboundary123"
VIDEO = bytes(range(256)) * 9000  # ~2.3 MB, spans several read chunks


def multipart(fields, files):
    body = b""
    for name, value in fields.items():
        body += (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                 f"{value}\r\n").encode()
    for name, (filename, data) in files.items():
        body += (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"; '
                 f'filename="{filename}"\r\n\r\n').encode() + data + b"\r\n"
    return body + f"--{BOUNDARY}--\r\n".encode()


class ServerTests(unittest.TestCase):
    def setUp(self):
        quiet = mock.patch.object(server.MovieHandler, "log_message", lambda *args: None)
        quiet.start()
        self.addCleanup(quiet.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for folder in ("data", "js", "media/videos", "media/thumbnails"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "index.html").write_text("home")
        (self.root / "admin.html").write_text("admin")
        (self.root / "js" / "app.js").write_text("//")
        (self.root / "server.py").write_text("secret")
        (self.root / "media" / "videos" / "shared.mp4").write_bytes(b"shared")
        old = {"id": "mov_001", "title": "Old", "description": "", "studio": "S",
               "category": "C", "cast": [], "thumbnail": "./media/thumbnails/none.jpg",
               "video": "./media/videos/shared.mp4", "addedAt": "2026-01-01"}
        server.save_movies(self.root, [old, {**old, "id": "mov_002"}])

        httpd = server.make_server("127.0.0.1", 0, self.root, PASSWORD)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.base = f"http://127.0.0.1:{httpd.server_port}"

    def request(self, method, path, body=None, headers=None, password=PASSWORD):
        headers = dict(headers or {})
        if password:
            headers["Authorization"] = f"Bearer {password}".encode().decode("latin-1")
        request = Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read(), response.headers
        except HTTPError as error:
            with error:
                return error.code, error.read(), error.headers

    def upload(self, title="New", video_name="my film.mp4"):
        body = multipart(
            {"title": title, "cast": "A, B ,", "description": "Line & more = ok"},
            {"video": (video_name, VIDEO), "thumbnail": ("poster.JPG", b"jpg-bytes")},
        )
        headers = {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"}
        return self.request("POST", "/api/movies", body, headers)

    def media_files(self):
        return sorted(p.name for p in (self.root / "media").rglob("*") if p.is_file())

    def test_serves_site_files_only(self):
        for path in ("/", "/admin.html", "/js/app.js?v=1", "/data/movies.json", "/health"):
            self.assertEqual(self.request("GET", path)[0], 200, path)
        for path in ("/server.py", "/js/../server.py", "/js/%2e%2e/server.py",
                     "/media/..%5cserver.py", "/data/", "/missing.css"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_range_requests(self):
        (self.root / "media" / "videos" / "r.mp4").write_bytes(b"0123456789")
        for value, expected in (("bytes=2-5", b"2345"), ("bytes=7-", b"789"), ("bytes=-3", b"789")):
            status, body, headers = self.request("GET", "/media/videos/r.mp4", headers={"Range": value})
            self.assertEqual((status, body), (206, expected), value)
        self.assertEqual(headers["Content-Range"], "bytes 7-9/10")
        status, _, headers = self.request("GET", "/media/videos/r.mp4", headers={"Range": "bytes=99-"})
        self.assertEqual((status, headers["Content-Range"]), (416, "bytes */10"))

    def test_password_required(self):
        for method, path in (("POST", "/api/auth"), ("DELETE", "/api/movies/mov_001")):
            self.assertEqual(self.request(method, path, password=None)[0], 401)
            self.assertEqual(self.request(method, path, password="wrong")[0], 401)
        self.assertEqual(self.request("POST", "/api/auth")[0], 200)
        self.assertEqual(len(server.load_movies(self.root)), 2)

    def test_upload_stores_exact_bytes(self):
        status, body, _ = self.upload()
        self.assertEqual(status, 201, body)
        movie = json.loads(body)
        self.assertEqual(movie["id"], "mov_003")
        self.assertEqual(movie["cast"], ["A", "B"])
        self.assertEqual(movie["description"], "Line & more = ok")
        self.assertEqual(movie["video"], "./media/videos/mov_003_my_film.mp4")
        self.assertEqual((self.root / movie["video"]).read_bytes(), VIDEO)
        self.assertEqual((self.root / movie["thumbnail"]).read_bytes(), b"jpg-bytes")
        self.assertEqual(server.load_movies(self.root)[-1], movie)

    def test_boundary_split_across_reads(self):
        for chunk in (1, 7, 64):
            with mock.patch.object(server, "CHUNK", chunk), mock.patch(__name__ + ".VIDEO", b"ab\r\n--cd" * 20):
                movie = json.loads(self.upload()[1])
                self.assertEqual((self.root / movie["video"]).read_bytes(), VIDEO, chunk)

    def test_rejected_upload_leaves_nothing_behind(self):
        before = self.media_files()
        self.assertEqual(self.upload(title="")[0], 400)
        self.assertEqual(self.upload(video_name="evil.html")[0], 400)
        self.assertEqual(self.media_files(), before)
        self.assertEqual(len(server.load_movies(self.root)), 2)

    def test_update(self):
        body = json.dumps({"title": "Tom & Jerry = 100%", "cast": "X, Y", "id": "hack"}).encode()
        self.assertEqual(self.request("PUT", "/api/movies/mov_002", body)[0], 200)
        first, second = server.load_movies(self.root)
        self.assertEqual(first["title"], "Old")
        self.assertEqual((second["id"], second["title"], second["cast"]),
                         ("mov_002", "Tom & Jerry = 100%", ["X", "Y"]))
        self.assertEqual(self.request("PUT", "/api/movies/nope", body)[0], 404)

    def test_delete_removes_only_that_movies_unshared_files(self):
        added = json.loads(self.upload()[1])
        self.assertEqual(self.request("DELETE", f"/api/movies/{added['id']}")[0], 200)
        self.assertEqual(self.media_files(), ["shared.mp4"])
        # mov_002 still uses shared.mp4, so deleting mov_001 must keep it
        self.assertEqual(self.request("DELETE", "/api/movies/mov_001")[0], 200)
        self.assertEqual(self.media_files(), ["shared.mp4"])
        self.assertEqual([m["id"] for m in server.load_movies(self.root)], ["mov_002"])
        self.assertEqual(self.request("DELETE", "/api/movies/mov_001")[0], 404)


class MovieDataTests(unittest.TestCase):
    def test_movie_ids_are_unique(self):
        ids = [m["id"] for m in server.load_movies(server.BASE_DIR)]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
