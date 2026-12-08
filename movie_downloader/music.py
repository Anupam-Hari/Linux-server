"""
Songs wait in a review folder until you choose a MusicBrainz match, then get
tags and cover art and move to:
    <music>/Artist/Album (Year)/Title.ext
    <music>/Artist/Singles/Title.ext        (no album known)
"""

import base64
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3
from mutagen.mp4 import MP4, MP4Cover

from add_movie import MovieError

AUDIO_EXTENSIONS = {".mp3", ".flac", ".m4a", ".ogg", ".opus"}
USER_AGENT = "HomeMediaAdder/1.0 (self-hosted personal app)"
LOCK = threading.RLock()     # guards the review folder
MB_LOCK = threading.Lock()   # MusicBrainz allows about one request a second
last_request = 0.0


def musicbrainz(path, **params):
    global last_request
    url = f"https://musicbrainz.org/ws/2/{path}?" + urlencode({**params, "fmt": "json"})
    with MB_LOCK:
        for attempt in range(4):
            time.sleep(max(0, last_request + 1.1 - time.monotonic()) + attempt * 2)
            try:
                with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
                    return json.load(response)
            except HTTPError as error:
                if error.code == 404:
                    raise MovieError("MusicBrainz has nothing with that ID")
                if error.code != 503 or attempt == 3:
                    raise MovieError(f"MusicBrainz error {error.code}; try Search again")
            except (OSError, ValueError) as error:
                if attempt == 3:
                    raise MovieError(f"Could not reach MusicBrainz: {error}")
            finally:
                last_request = time.monotonic()


def candidate(recording):
    """Turn a MusicBrainz recording into one choice, picking its most likely album."""
    def rank(release):
        group = release.get("release-group") or {}
        return (release.get("status") != "Official", group.get("primary-type") != "Album",
                bool(group.get("secondary-types")), release.get("date") or "9999")

    credits = recording.get("artist-credit") or []
    artist = "".join(c.get("name", "") + c.get("joinphrase", "") for c in credits)
    release = min(recording.get("releases") or [{}], key=rank)
    group = release.get("release-group") or {}
    medium = (release.get("media") or [{}])[0]
    track = (medium.get("track") or medium.get("tracks") or [{}])[0]
    year = (group.get("first-release-date") or release.get("date") or "")[:4]
    return {
        "recording_id": recording.get("id", ""),
        "title": recording.get("title", ""),
        "artist": artist,
        "albumartist": credits[0].get("name", artist) if credits else artist,
        "album": release.get("title", ""),
        "release_id": release.get("id", ""),
        "group_id": group.get("id", ""),
        "year": year,
        "track": str(track.get("number") or ""),
        "disc": str(medium.get("position") or ""),
        "length": int((recording.get("length") or 0) / 1000),
        # Lower is better: official studio albums, then singles, then live and compilations
        "quality": 0 if release.get("status") == "Official" and not group.get("secondary-types")
        and group.get("primary-type") == "Album" else
        1 if release.get("status") == "Official" and not group.get("secondary-types") else
        2 if release.get("status") == "Official" else 3,
    }


def best_first(found, length=0):
    """Order choices: right length (when the file's is known), then release quality, then age."""
    def rank(c):
        differs = bool(length) and (not c["length"] or abs(c["length"] - length) > 7)
        return differs, c["quality"], c["year"] or "9999", abs(c["length"] - length) if length else 0

    unique = {}
    for c in sorted(found, key=rank):
        unique.setdefault((c["artist"].lower(), c["title"].lower(), c["album"].lower()), c)
    return list(unique.values())


def search(artist, title, mbid=""):
    if mbid:
        match = re.search(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", mbid.lower())
        if not match:
            raise MovieError("A MusicBrainz ID looks like b1a9c0e9-d987-4042-ae91-78d6a3267d69")
        return [candidate(musicbrainz(f"recording/{match.group(0)}", inc="artist-credits+releases+release-groups+media"))]
    if not title:
        raise MovieError("Type a title to search for")

    def quoted(value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    query = f"recording:{quoted(title)}" + (f" AND artist:{quoted(artist)}" if artist else "")
    found = musicbrainz("recording", query=query, limit=100).get("recordings", [])
    if not found:  # looser search for slightly wrong spellings
        words = " ".join(re.findall(r"\w+", f"{artist} {title}")).lower()
        found = musicbrainz("recording", query=words, limit=25).get("recordings", []) if words else []
    # Drop weak text matches before ranking by release
    top = max((int(r.get("score", 100)) for r in found), default=0)
    return [candidate(r) for r in found if int(r.get("score", 100)) >= top - 10]


def guess(path, filename):
    """Best guess at artist and title from the file's tags, then its name."""
    tags, length = {}, 0
    try:
        audio = mutagen.File(path, easy=True)
    except Exception:
        audio = None
    if audio is not None:
        length = int(getattr(audio.info, "length", 0))
        for key in ("artist", "title", "album"):
            value = (audio.tags or {}).get(key)
            if value:
                tags[key] = str(value[0])
    stem = re.sub(r"^\d{1,3}[ ._-]+", "", Path(filename).stem.replace("_", " ")).strip()
    artist, separator, title = stem.partition(" - ")
    if not separator:
        artist, title = "", stem
    return {"artist": tags.get("artist") or artist, "title": tags.get("title") or title,
            "album": tags.get("album", ""), "length": length}


def item_folder(review, item_id):
    if not re.fullmatch(r"[0-9a-f]{32}", str(item_id)) or not (review / item_id / "info.json").is_file():
        raise MovieError("That song is no longer waiting")
    return review / item_id


def read_item(folder):
    return json.loads((folder / "info.json").read_text(encoding="utf-8"))


def save_item(folder, info):
    temp = folder / "info.tmp"
    temp.write_text(json.dumps(info), encoding="utf-8")
    temp.replace(folder / "info.json")


def list_review(review):
    with LOCK:
        files = sorted(review.glob("*/info.json"), key=lambda p: p.stat().st_ctime)
        return [read_item(p.parent) for p in files]


def queue_file(path, filename, review, artist="", title="", mbid=""):
    """Move a downloaded or uploaded song into the review folder and look it up."""
    path = Path(path)
    suffix = Path(filename).suffix.lower()
    if suffix not in AUDIO_EXTENSIONS:
        raise MovieError("Supported formats: " + ", ".join(sorted(AUDIO_EXTENSIONS)))
    item_id = uuid.uuid4().hex
    guessed = guess(path, filename)
    info = {**guessed, "id": item_id, "filename": filename, "file": "song" + suffix,
            "artist": artist or guessed["artist"], "title": title or guessed["title"],
            "candidates": [], "note": "Looking for matches…"}
    with LOCK:
        folder = review / item_id
        folder.mkdir(parents=True)
        shutil.move(str(path), folder / info["file"])
        save_item(folder, info)
    threading.Thread(target=find_matches, args=(review, item_id, info["artist"], info["title"], mbid), daemon=True).start()
    return item_id


def find_matches(review, item_id, artist, title, mbid=""):
    """Search MusicBrainz and store the choices with the waiting song."""
    try:
        found, note = search(artist, title, mbid), ""
        if not found:
            note = "No matches. Change the artist or title and search again, or keep as is."
    except Exception as error:
        found, note = [], str(error)
    with LOCK:
        try:
            folder = item_folder(review, item_id)
        except MovieError:
            return  # chosen or removed while we were searching
        info = read_item(folder)
        found = best_first(found, info["length"])
        info.update(artist=artist, title=title, candidates=found[:5], note=note)
        save_item(folder, info)


def discard(review, item_id):
    with LOCK:
        shutil.rmtree(item_folder(review, item_id))


def safe_name(value, fallback):
    clean = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value).split()).strip(". ")
    return clean[:120] or fallback


def cover_art(group_id):
    if not group_id:
        return None
    try:
        request = Request(f"https://coverartarchive.org/release-group/{group_id}/front-500",
                          headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=30) as response:
            image = response.read(5_000_001)
    except OSError:
        return None  # no cover is fine
    is_picture = image[:3] == b"\xff\xd8\xff" or image[:4] == b"\x89PNG"
    return image if is_picture and len(image) <= 5_000_000 else None


def write_tags(path, meta, image):
    audio = mutagen.File(path, easy=True)
    if audio is None:
        raise MovieError("That file does not look like audio")
    if audio.tags is None:
        audio.add_tags()
    values = {"title": meta["title"], "artist": meta["artist"], "album": meta.get("album"),
              "albumartist": meta.get("albumartist") or meta["artist"], "date": meta.get("year"),
              "tracknumber": meta.get("track"), "discnumber": meta.get("disc"),
              "musicbrainz_trackid": meta.get("recording_id"), "musicbrainz_albumid": meta.get("release_id"),
              "musicbrainz_releasegroupid": meta.get("group_id")}
    for key, value in values.items():
        # Vinyl numbers like "B4" are not valid track numbers
        if value and not (key == "tracknumber" and not str(value).isdigit()):
            try:
                audio[key] = str(value)
            except (KeyError, ValueError):
                pass  # this format has no such tag
    audio.save()
    if image:
        embed_cover(path, image)


def embed_cover(path, image):
    mime = "image/png" if image[:4] == b"\x89PNG" else "image/jpeg"
    suffix = path.suffix.lower()
    if suffix == ".mp3":
        tags = ID3(path)
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=image))
        tags.save(path)
    elif suffix == ".m4a":
        audio = MP4(path)
        kind = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(image, imageformat=kind)]
        audio.save()
    else:
        picture = Picture()
        picture.type, picture.mime, picture.data = 3, mime, image
        if suffix == ".flac":
            audio = FLAC(path)
            audio.clear_pictures()
            audio.add_picture(picture)
        else:
            audio = mutagen.File(path)
            audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode()]
        audio.save()


def approve(review, music, item_id, index=None, manual=None):
    """File a waiting song using a chosen match (index) or typed details (manual)."""
    with LOCK:
        folder = item_folder(review, item_id)
        info = read_item(folder)
    if manual is None:
        if not isinstance(index, int) or not 0 <= index < len(info["candidates"]):
            raise MovieError("Choose one of the matches")
        meta = dict(info["candidates"][index])
        # Search results may give a reissue's year; ask when the album first came out
        if meta.get("group_id"):
            try:
                first = musicbrainz(f"release-group/{meta['group_id']}").get("first-release-date", "")
                meta["year"] = first[:4] or meta["year"]
            except MovieError:
                pass
    else:
        meta = {key: str(manual.get(key) or "").strip()[:300] for key in ("artist", "title", "album")}
        if not (meta["artist"] and meta["title"]):
            raise MovieError("Enter the artist and the title")
    image = cover_art(meta.get("group_id"))

    with LOCK:
        folder = item_folder(review, item_id)  # it may have been handled meanwhile
        source = folder / info["file"]
        album = safe_name(meta.get("album", ""), "")
        if album and meta.get("year"):
            album = f"{album} ({meta['year']})"
        target = (music / safe_name(meta.get("albumartist") or meta["artist"], "Unknown artist")
                  / (album or "Singles") / f"{safe_name(meta['title'], 'Untitled')}{source.suffix}")
        if target.exists():
            raise MovieError("That song is already in the library")
        try:
            write_tags(source, meta, image)
        except mutagen.MutagenError as error:
            raise MovieError(f"Could not write tags: {error}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), target)
        # A folder image suits one album, not a mixed Singles folder
        if image and album:
            cover = target.parent / ("cover.png" if image[:4] == b"\x89PNG" else "cover.jpg")
            if not cover.exists():
                cover.write_bytes(image)
        shutil.rmtree(folder)
    return target
