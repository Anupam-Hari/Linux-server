#!/usr/bin/env python3
"""
Make Jellyfin playlists from the folders in your music library.

Every top-level folder you choose (English, Malayalam, ...) becomes a playlist
with the same name, holding the songs Jellyfin has found inside it. Songs are
only ever added: nothing is removed from a playlist or from the library.

Needs JELLYFIN_URL and JELLYFIN_API_KEY. Optional:
    JELLYFIN_USER        whose playlists to use (default: the first administrator)
    JELLYFIN_MUSIC_PATH  where Jellyfin sees the music (default: /media/music)

    python playlists.py                          list the folders
    python playlists.py English Malayalam        create or update those playlists
    python playlists.py --dry-run English        show what would change
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BATCH = 100  # songs per request


class PlaylistError(Exception):
    pass


class Jellyfin:
    def __init__(self, url=None, key=None, user=None):
        self.url = (url or os.environ.get("JELLYFIN_URL", "")).rstrip("/")
        self.key = key or os.environ.get("JELLYFIN_API_KEY", "")
        self.user = user if user is not None else os.environ.get("JELLYFIN_USER", "")
        if not (self.url and self.key):
            raise PlaylistError("Jellyfin is not set up: JELLYFIN_URL and JELLYFIN_API_KEY are missing")
        self._user_id = None

    def call(self, method, path, query=None, body=None):
        url = f"{self.url}{path}" + (f"?{urlencode(query)}" if query else "")
        headers = {"Authorization": f'MediaBrowser Token="{self.key}"'}
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        try:
            with urlopen(Request(url, data=data, method=method, headers=headers), timeout=60) as response:
                text = response.read()
        except HTTPError as error:
            if error.code in (401, 403):
                raise PlaylistError("Jellyfin rejected the API key")
            raise PlaylistError(f"Jellyfin error {error.code} for {method} {path}")
        except OSError as error:
            raise PlaylistError(f"Could not reach Jellyfin: {error}")
        return json.loads(text) if text else None

    def items(self, **query):
        """Every item matching the query, fetched a page at a time."""
        found, start = [], 0
        while True:
            page = self.call("GET", "/Items", {**query, "recursive": "true", "startIndex": start, "limit": 500})
            found += page.get("Items", [])
            start += 500
            if start >= page.get("TotalRecordCount", 0) or not page.get("Items"):
                return found

    @property
    def user_id(self):
        if self._user_id is None:
            users = self.call("GET", "/Users") or []
            if self.user:
                match = [u for u in users if u["Name"].lower() == self.user.lower()]
            else:
                match = [u for u in users if (u.get("Policy") or {}).get("IsAdministrator")]
            if not match:
                raise PlaylistError(f"No Jellyfin user found{' called ' + self.user if self.user else ''}")
            self._user_id = match[0]["Id"]
        return self._user_id


def songs_by_folder(jellyfin, music_path=None):
    """Map each top-level music folder to its songs, oldest first."""
    root = (music_path or os.environ.get("JELLYFIN_MUSIC_PATH", "/media/music")).rstrip("/") + "/"
    audio = jellyfin.items(includeItemTypes="Audio", fields="Path,DateCreated", userId=jellyfin.user_id)
    folders = defaultdict(list)
    for song in audio:
        path = (song.get("Path") or "").replace("\\", "/")
        parts = path[len(root):].split("/") if path.startswith(root) else []
        if len(parts) >= 2:  # a song directly in the music folder belongs to no playlist
            folders[parts[0]].append(song)
    for songs in folders.values():
        songs.sort(key=lambda s: (s.get("DateCreated", ""), s.get("Path", "")))
    return dict(sorted(folders.items(), key=lambda pair: pair[0].lower()))


def existing_playlists(jellyfin):
    found = jellyfin.items(includeItemTypes="Playlist", userId=jellyfin.user_id)
    return {p["Name"].lower(): p["Id"] for p in found}


def sync(jellyfin, names, dry_run=False, music_path=None):
    """Create or update one playlist per folder name; returns a result for each."""
    folders = songs_by_folder(jellyfin, music_path)
    unknown = [n for n in names if n not in folders]
    if unknown:
        raise PlaylistError("Jellyfin has no songs in: " + ", ".join(unknown)
                            + ". Scan the library first, or check the folder name.")
    playlists = existing_playlists(jellyfin)
    results = []
    for name in names:
        wanted = [song["Id"] for song in folders[name]]
        playlist_id = playlists.get(name.lower())
        have = set()
        if playlist_id:
            for item in jellyfin.call("GET", f"/Playlists/{playlist_id}/Items",
                                      {"userId": jellyfin.user_id, "limit": 100000}).get("Items", []):
                have.add(item["Id"])
        missing = [i for i in wanted if i not in have]
        results.append({"folder": name, "created": playlist_id is None, "added": len(missing),
                        "already": len(wanted) - len(missing), "total": len(wanted), "dry_run": dry_run})
        if dry_run or not missing:
            continue
        batches = [missing[i:i + BATCH] for i in range(0, len(missing), BATCH)]
        if playlist_id is None:
            created = jellyfin.call("POST", "/Playlists", body={
                "Name": name, "Ids": batches[0], "UserId": jellyfin.user_id, "MediaType": "Audio"})
            playlist_id, batches = created["Id"], batches[1:]
        for batch in batches:
            jellyfin.call("POST", f"/Playlists/{playlist_id}/Items",
                          {"ids": ",".join(batch), "userId": jellyfin.user_id})
    return results


def describe(result):
    action = "would create" if result["dry_run"] and result["created"] else "created" if result["created"] else None
    verb = "would add" if result["dry_run"] else "added"
    line = f"{result['folder']}: {verb} {result['added']}, already there {result['already']}"
    return f"{line} ({action} the playlist)" if action else line


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", nargs="*", help="folder names; leave out to list them")
    parser.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    args = parser.parse_args()
    try:
        jellyfin = Jellyfin()
        if not args.folders:
            for name, songs in songs_by_folder(jellyfin).items():
                print(f"{name}: {len(songs)} songs")
            return
        for result in sync(jellyfin, args.folders, args.dry_run):
            print(describe(result))
    except PlaylistError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
