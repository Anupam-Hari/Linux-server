import json
import threading
import unittest
from datetime import date
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_MOVIE_FIELDS = {
    "id",
    "title",
    "description",
    "studio",
    "category",
    "cast",
    "thumbnail",
    "video",
    "addedAt",
}


class SiteMarkupParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []
        self.declarations = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def handle_decl(self, declaration):
        self.declarations.append(declaration.lower())

    def handle_data(self, data):
        self.text.append(data)


class SiteContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.parser = SiteMarkupParser()
        cls.parser.feed(cls.html)
        cls.elements_by_id = {
            attrs["id"]: (tag, attrs)
            for tag, attrs in cls.parser.elements
            if "id" in attrs
        }
        cls.ids = [
            attrs["id"]
            for _tag, attrs in cls.parser.elements
            if "id" in attrs
        ]

    def test_page_has_the_required_phase_one_elements(self):
        self.assertIn("doctype html", self.parser.declarations, "index.html needs an HTML5 doctype")
        html_attrs = next(
            (attrs for tag, attrs in self.parser.elements if tag == "html"),
            {},
        )
        self.assertEqual(html_attrs.get("lang"), "en", "The page must declare its language")
        self.assertIn("h1", [tag for tag, _attrs in self.parser.elements], "The page needs a site title")
        self.assertIn(
            "My Movie Library",
            "".join(self.parser.text),
            "The visible site title is missing",
        )
        self.assertTrue(
            any(tag == "title" for tag, _attrs in self.parser.elements),
            "The browser tab title is missing",
        )
        meta_tags = [
            attrs
            for tag, attrs in self.parser.elements
            if tag == "meta"
        ]
        self.assertTrue(
            any(attrs.get("charset", "").lower() == "utf-8" for attrs in meta_tags),
            "The page must declare UTF-8 encoding",
        )
        self.assertTrue(
            any(attrs.get("name", "").lower() == "viewport" for attrs in meta_tags),
            "The page must declare a responsive viewport",
        )
        self.assertEqual(
            len(self.ids),
            len(set(self.ids)),
            "HTML element IDs must be unique for reliable DOM selection",
        )

        elements = self.elements_by_id
        expected_tags = {
            "movie-grid": "div",
            "player-modal": "div",
            "video-player": "video",
            "close-modal": "button",
            "movie-title": "h2",
            "movie-studio": "p",
            "movie-category": "span",
            "movie-cast": "div",
            "movie-description": "p",
        }

        for element_id, expected_tag in expected_tags.items():
            with self.subTest(element_id=element_id):
                self.assertIn(
                    element_id,
                    elements,
                    f"index.html is missing the required #{element_id} element",
                )
                self.assertEqual(
                    elements[element_id][0],
                    expected_tag,
                    f"#{element_id} must be a <{expected_tag}>",
                )

        modal_classes = elements["player-modal"][1].get("class", "").split()
        self.assertIn("hidden", modal_classes, "#player-modal must start hidden")
        video_attrs = elements["video-player"][1]
        self.assertIn("controls", video_attrs, "The video player must expose controls")
        self.assertEqual(video_attrs.get("preload"), "metadata")
        self.assertNotIn("src", video_attrs, "The player must not load a movie before selection")
        self.assertTrue(
            any(
                tag == "header" and "site-header" in attrs.get("class", "").split()
                for tag, attrs in self.parser.elements
            ),
            "The page must include its site header",
        )

    def test_local_stylesheet_and_script_references_resolve(self):
        references = [
            attrs.get("href")
            for tag, attrs in self.parser.elements
            if tag == "link" and attrs.get("rel") == "stylesheet"
        ]
        references.extend(
            attrs.get("src")
            for tag, attrs in self.parser.elements
            if tag == "script"
        )
        self.assertTrue(references, "No local CSS or JavaScript resources were found")

        for reference in references:
            with self.subTest(reference=reference):
                if not reference:
                    self.fail("A stylesheet or script reference is missing its URL")
                    continue
                self.assertTrue(
                    reference.startswith("./"),
                    f"Resource references must use portable ./ paths: {reference!r}",
                )
                self.assertFalse("://" in reference, "External resource URLs are not permitted")
                self.assertTrue(
                    (ROOT / reference).is_file(),
                    f"Referenced resource does not exist: {reference}",
                )

    def test_stylesheet_meets_the_phase_one_layout_contract(self):
        css_path = ROOT / "css" / "styles.css"
        css = css_path.read_text(encoding="utf-8")
        self.assertLessEqual(
            len(css.splitlines()),
            120,
            f"{css_path} must stay under the 120-line Phase 1 limit",
        )
        self.assertIn("#121212", css, "The stylesheet must use the specified dark background")
        self.assertIn("#f5f5f5", css, "The stylesheet must use the specified light text")
        self.assertRegex(
            css,
            r"repeat\(\s*auto-fill\s*,\s*minmax\(\s*220px\s*,\s*1fr\s*\)\s*\)",
            "Movie cards must use the specified responsive 220px grid minimum",
        )
        self.assertRegex(
            css,
            r"\.hidden\s*\{[^}]*display\s*:\s*none",
            "The hidden class must actually hide the modal",
        )
        for rule in ("position: fixed", "align-items: center", "justify-content: center"):
            self.assertIn(rule, css, f"The modal overlay must be centered ({rule})")
        self.assertIn("@media", css, "The layout must include a responsive breakpoint")

    def test_movies_data_matches_the_schema_and_uses_existing_relative_media(self):
        data_path = ROOT / "data" / "movies.json"
        movies = json.loads(data_path.read_text(encoding="utf-8"))
        self.assertIsInstance(movies, list, "movies.json must contain a JSON array")
        self.assertGreaterEqual(
            len(movies),
            2,
            "Phase 1 requires at least two sample movies; keep this open for future additions",
        )

        seen_ids = set()
        for index, movie in enumerate(movies):
            with self.subTest(movie_index=index):
                if not isinstance(movie, dict):
                    self.fail(f"Movie #{index} must be an object, got {type(movie).__name__}")
                    continue

                actual_fields = set(movie)
                if actual_fields != REQUIRED_MOVIE_FIELDS:
                    missing = sorted(REQUIRED_MOVIE_FIELDS - actual_fields)
                    extra = sorted(actual_fields - REQUIRED_MOVIE_FIELDS)
                    self.fail(f"Movie #{index} has missing fields {missing} and unexpected fields {extra}")
                    continue

                invalid_text_fields = [
                    field
                    for field in REQUIRED_MOVIE_FIELDS - {"cast", "addedAt"}
                    if not isinstance(movie[field], str) or not movie[field].strip()
                ]
                if invalid_text_fields:
                    self.fail(f"Movie #{index} fields must be non-empty strings: {invalid_text_fields}")
                    continue

                self.assertNotIn(movie["id"], seen_ids, f"Duplicate movie id: {movie['id']}")
                seen_ids.add(movie["id"])
                if not isinstance(movie["cast"], list):
                    self.fail(f"Movie #{index}: cast must be an array, got {type(movie['cast']).__name__}")
                else:
                    invalid_cast = [
                        actor
                        for actor in movie["cast"]
                        if not isinstance(actor, str) or not actor.strip()
                    ]
                    self.assertFalse(
                        invalid_cast,
                        f"Movie #{index}: cast entries must be non-empty strings: {invalid_cast!r}",
                    )

                if not isinstance(movie["addedAt"], str):
                    self.fail(f"Movie #{index}: addedAt must be an ISO date string")
                    continue
                try:
                    date.fromisoformat(movie["addedAt"])
                except ValueError as error:
                    self.fail(f"Movie #{index}: invalid addedAt date {movie['addedAt']!r}: {error}")

                for field in ("thumbnail", "video"):
                    media_path = movie[field]
                    self.assertTrue(
                        media_path.startswith("./"),
                        f"Movie #{index}: {field} must start with './': {media_path!r}",
                    )
                    self.assertNotIn(
                        "\\",
                        media_path,
                        f"Movie #{index}: {field} must use portable '/' separators",
                    )
                    pure_path = PurePosixPath(media_path[2:])
                    if any(part in ("", ".", "..") for part in pure_path.parts):
                        self.fail(f"Movie #{index}: unsafe relative {field} path: {media_path!r}")
                        continue
                    resolved = (ROOT / Path(*pure_path.parts)).resolve()
                    try:
                        resolved.relative_to(ROOT.resolve())
                    except ValueError:
                        self.fail(f"Movie #{index}: {field} escapes the project directory")
                        continue
                    self.assertTrue(
                        resolved.is_file(),
                        f"Movie #{index}: referenced {field} does not exist: {media_path}",
                    )


class QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass


class StaticHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = lambda *args, **kwargs: QuietStaticHandler(
            *args, directory=str(ROOT), **kwargs
        )
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=5)

    def test_phase_one_page_and_assets_are_served_over_http(self):
        expected_content_types = {
            "/": "text/html",
            "/data/movies.json": "application/json",
            "/css/styles.css": "text/css",
            "/js/app.js": "text/javascript",
        }
        for route, expected_type in expected_content_types.items():
            with self.subTest(route=route):
                try:
                    with urlopen(self.base_url + route, timeout=5) as response:
                        body = response.read()
                        self.assertEqual(response.status, 200)
                        self.assertIn(
                            expected_type,
                            response.headers.get("Content-Type", ""),
                            f"Unexpected content type for {route}",
                        )
                        self.assertTrue(body, f"The HTTP response for {route} was empty")
                except URLError as error:
                    self.fail(f"Could not fetch {route} from the local test server: {error}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
