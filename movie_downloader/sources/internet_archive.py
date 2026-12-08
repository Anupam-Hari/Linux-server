"""Internet Archive (archive.org), limited to openly licensed and permitted items."""

import re
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from .base import SourceError, get_json

# The site accepts uploads from anyone, so only ask for items marked Creative
# Commons or public domain, or in collections shared with permission
ALLOWED = ("(licenseurl:(*creativecommons* OR *publicdomain*) OR collection:(prelinger OR netlabels OR etree))"
           " AND NOT access-restricted-item:true AND NOT collection:stream_only")
MEDIA_TYPES = {"movies": "movies", "music": "audio OR etree"}
VIDEO = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v")
AUDIO = (".mp3", ".flac", ".ogg", ".opus", ".m4a")  # in order of preference


def first(value):
    """Metadata fields can be a single value or a list."""
    return value[0] if isinstance(value, list) and value else value or ""


def number(value, kind=float):
    try:
        return kind(float(value))
    except (TypeError, ValueError):
        return 0


def seconds(value):
    """Lengths arrive as "888.06" or "4:05"."""
    total = 0
    for part in str(value or "").split(":"):
        total = total * 60 + number(part)
    return int(total)


def license_name(url, collections):
    url = str(first(url))
    if "publicdomain" in url:
        return "Public domain"
    match = re.search(r"creativecommons\.org/licenses/([a-z-]+)", url)
    if match:
        return f"CC {match.group(1).upper()}"
    if "etree" in collections:
        return "Live recording (artist allows sharing)"
    if "netlabels" in collections:
        return "Netlabel release"
    if "prelinger" in collections:
        return "Prelinger collection"
    return ""


class InternetArchive:
    name = "archive"
    label = "Internet Archive"
    kinds = ("movies", "music")

    def search(self, query, kind):
        words = " ".join(re.findall(r"\w+", query))
        # Lower case, so words like "or" and "not" are not read as search operators
        words = words.lower()
        if not words:
            raise SourceError("Type something to search for")
        params = [("q", f"(title:({words}) OR creator:({words})) AND mediatype:({MEDIA_TYPES[kind]}) AND {ALLOWED}"),
                  ("sort[]", "downloads desc"), ("rows", "25"), ("output", "json")]
        params += [("fl[]", field) for field in ("identifier", "title", "creator", "year", "licenseurl", "collection")]
        data = get_json("https://archive.org/advancedsearch.php?" + urlencode(params))
        results = []
        for doc in data.get("response", {}).get("docs", []):
            collections = doc.get("collection") or []
            results.append({
                "id": doc["identifier"],
                "title": str(first(doc.get("title")) or doc["identifier"]),
                "creator": str(first(doc.get("creator"))),
                "year": number(first(doc.get("year")), int) or None,
                "license": license_name(doc.get("licenseurl"), collections),
                "page": f"https://archive.org/details/{quote(doc['identifier'])}",
            })
        return results

    def files(self, item_id, kind):
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,200}", item_id) or item_id in (".", ".."):
            raise SourceError("Unknown item")
        data = get_json(f"https://archive.org/metadata/{item_id}")
        artist = str(first(data.get("metadata", {}).get("creator")))
        wanted = VIDEO if kind == "movies" else AUDIO
        found = [f for f in data.get("files", [])
                 if f.get("private") != "true" and f.get("name", "").lower().endswith(wanted)]
        if kind == "music":
            found = self.one_per_track(found)
        else:
            found.sort(key=lambda f: number(f.get("size")), reverse=True)
        return [{
            "name": f["name"],
            "url": f"https://archive.org/download/{item_id}/{quote(f['name'])}",
            "size": number(f.get("size"), int),
            "length": seconds(f.get("length")),
            "title": str(first(f.get("title"))),
            "artist": str(first(f.get("artist") or f.get("creator")) or artist),
        } for f in found[:200]]

    @staticmethod
    def one_per_track(files):
        """The site keeps several formats of each track; keep the preferred one."""
        tracks = {}
        for f in files:
            stem = str(PurePosixPath(str(first(f.get("original")) or f["name"])).with_suffix(""))
            rank = (AUDIO.index(PurePosixPath(f["name"]).suffix.lower()), -number(f.get("size")))
            if stem not in tracks or rank < tracks[stem][0]:
                tracks[stem] = (rank, f)
        # Originals carry the title and track number that converted copies may lack
        by_name = {f["name"]: f for f in files}
        chosen = []
        for stem, (_, f) in sorted(tracks.items()):
            original = by_name.get(str(first(f.get("original"))), {})
            chosen.append({**original, **{k: v for k, v in f.items() if v}})
        return chosen
