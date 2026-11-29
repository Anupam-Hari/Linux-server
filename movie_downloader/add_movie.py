#!/usr/bin/env python3
"""
Put a video into a Jellyfin-style folder:
    movies  <dest>/Title (Year)/Title (Year).ext
    shows   <dest>/Title (Year)/Season 01/<episode files>
    other   <dest>/Title/<video files>

Only download films you have the right to download (public domain,
Creative Commons, or files you were given permission to fetch).

SOURCE can be a direct http(s) link, a magnet link, a .torrent file (all
fetched with aria2c) or a video file already on this computer (copied).
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from xml.etree import ElementTree

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v"}
CATEGORIES = ("movies", "shows", "other")
START_TIMEOUT = 120  # seconds to wait for the first data before dropping a link


class MovieError(Exception):
    pass


def movie_name(title, year, imdb_id=""):
    clean = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).split()).strip(". ")
    if not clean:
        raise MovieError("The title is empty")
    # Jellyfin uses an [imdbid-...] tag to match the exact film
    tag = f" [imdbid-{imdb_id}]" if imdb_id else ""
    released = f" ({year})" if year else ""
    return f"{clean[:150]}{released}{tag}"


def is_remote(source):
    return source.startswith(("http://", "https://", "ftp://", "magnet:")) or source.endswith(".torrent")


def download(source, folder, on_line=None, on_start=None):
    if not shutil.which("aria2c"):
        raise MovieError("aria2c is not installed (Windows: winget install aria2.aria2, Ubuntu: sudo apt install aria2)")
    command = [
        "aria2c",
        f"--dir={folder}",
        "--seed-time=0",           # stop as soon as a torrent finishes
        "--follow-torrent=mem",    # a link to a .torrent downloads its contents
        "--bt-stop-timeout=900",   # give up on a torrent that stalls for 15 minutes
        "--file-allocation=none",  # no long silent pause before data arrives
        "--summary-interval=2",
        source,
    ]
    show = on_line or print
    # A magnet link runs as two downloads (details, then files); each gets the full wait
    status = {"id": None, "since": time.monotonic(), "alive": False, "dropped": False}
    finished = threading.Event()

    def watch(process):
        while not finished.wait(1):
            if not status["alive"] and time.monotonic() - status["since"] > START_TIMEOUT:
                status["dropped"] = True
                process.terminate()
                return

    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as process:
        if on_start:
            on_start(process)
        threading.Thread(target=watch, args=(process,), daemon=True).start()
        try:
            for line in process.stdout:
                progress = re.search(r"\[#(\w+) ([^/\s\]]+)/", line)
                if progress:
                    gid, received = progress.groups()
                    if gid != status["id"]:
                        if status["id"] is not None:
                            status.update(since=time.monotonic(), alive=False)
                        status["id"] = gid
                    if received != "0B":
                        status["alive"] = True
                show(line.strip())
        finally:
            finished.set()
    if status["dropped"]:
        raise MovieError(f"Dropped: no data after {START_TIMEOUT} seconds")
    if process.returncode != 0:
        raise MovieError(f"Download failed (aria2c exit code {process.returncode})")


def find_videos(folder):
    videos = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS)
    if not videos:
        raise MovieError("No video file found in the download")
    wanted = [p for p in videos if not re.search(r"(?i)(?<![a-z])sample(?![a-z])", p.stem)]
    return wanted or videos


def season_of(filename, default):
    """Read the season from names like Show.S02E05 or Show 2x05."""
    match = re.search(r"(?i)(?<![a-z0-9])(?:s(\d{1,2})[ ._-]*e\d{1,3}|(\d{1,2})x\d{2})(?!\d)", filename)
    return int(match.group(1) or match.group(2)) if match else default


def place(videos, target, name, category, season):
    """Move downloaded videos into the library folder."""
    if category == "movies":
        video = max(videos, key=lambda p: p.stat().st_size)
        moves = [(video, target / f"{name}{video.suffix.lower()}")]
    elif category == "shows":
        # Episodes keep their own names, which carry the episode numbers
        moves = [(v, target / f"Season {season_of(v.name, season):02d}" / v.name) for v in videos]
    elif len(videos) == 1:
        moves = [(videos[0], target / f"{name}{videos[0].suffix.lower()}")]
    else:
        moves = [(v, target / v.name) for v in videos]

    added = 0
    for video, final in moves:
        if final.exists():
            continue  # never overwrite an episode that is already there
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(video), final)
        added += 1
    if not added:
        raise MovieError("Those files are already in the library")


def write_nfo(folder, title, year, details, category="movies"):
    """Save details typed by hand, which Jellyfin reads from movie.nfo or tvshow.nfo."""
    if not any(details.get(key) for key in ("plot", "genre", "cast", "studio")):
        return
    root, filename = ("tvshow", "tvshow.nfo") if category == "shows" else ("movie", "movie.nfo")
    movie = ElementTree.Element(root)

    def add(parent, tag, text):
        ElementTree.SubElement(parent, tag).text = text

    def split(value):
        return [item.strip() for item in (value or "").split(",") if item.strip()]

    add(movie, "title", title)
    add(movie, "year", str(year))
    if details.get("plot"):
        add(movie, "plot", details["plot"])
    for genre in split(details.get("genre")):
        add(movie, "genre", genre)
    for studio in split(details.get("studio")):
        add(movie, "studio", studio)
    for name in split(details.get("cast")):
        add(ElementTree.SubElement(movie, "actor"), "name", name)
    ElementTree.ElementTree(movie).write(folder / filename, encoding="utf-8", xml_declaration=True)


def add_movie(source, title, year, dest, imdb_id="", details=None, on_line=None, on_start=None,
              category="movies", season=1):
    """Fetch or copy videos into a library and return the folder they went to."""
    name = movie_name(title, year, imdb_id)
    dest = Path(dest).resolve()
    target = dest / name
    # A show folder is reused so later episodes can be added
    if category != "shows" and target.exists():
        raise MovieError(f"Already exists: {name}")
    dest.mkdir(parents=True, exist_ok=True)

    # Work beside the library, so Jellyfin never scans a partial file
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".download-") as temp:
        temp = Path(temp)
        if is_remote(source):
            download(source, temp, on_line, on_start)
        else:
            video = Path(source)
            if not video.is_file() or video.suffix.lower() not in VIDEO_EXTENSIONS:
                raise MovieError(f"Not a video file: {video}")
            shutil.copy2(video, temp)
        place(find_videos(temp), target, name, category, season)

    if category != "other":
        write_nfo(target, title, year, details or {}, category)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("title")
    parser.add_argument("year", type=int)
    parser.add_argument("--category", choices=CATEGORIES, default="movies")
    parser.add_argument("--season", type=int, default=1, help="for shows, if file names don't say")
    parser.add_argument("--dest", default="library", help="library folder (default: ./library)")
    args = parser.parse_args()
    try:
        target = add_movie(args.source, args.title, args.year, args.dest,
                           category=args.category, season=args.season)
        print(f"Added to: {target}")
    except MovieError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
