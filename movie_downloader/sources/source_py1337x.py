"""1337x torrent metadata source."""

import sys
from pathlib import Path

REPO_PATH = Path(__file__).resolve().parent.parent / "1337x"

if str(REPO_PATH) not in sys.path:
    sys.path.insert(0, str(REPO_PATH))

from py1337x.mypy1337x import MyPy1337x
from py1337x.types import category, sort


class Py1337xSource:
    name = "py1337x"
    label = "1337x"
    kinds = ("movies","music")

    def __init__(self):
        self.client = MyPy1337x()

    def search(self, query, kind):
        if kind not in self.kinds:
            return []

        results = self.client.search(
            query,
            sort_by=sort.SEEDERS,
            category=category.MOVIES if kind == "movies" else category.MUSIC
        )

        items = []

        for torrent in results.items:
            items.append({
                "id": torrent.torrent_id,
                "title": torrent.name,
                "seeders": int(torrent.seeders or 0),
                "leechers": int(torrent.leechers or 0),
                "size": torrent.size,
                "page": torrent.url,
                "license": "Unverified — permission required",
            })

        items.sort(
            key=lambda item: item["seeders"],
            reverse=True
        )

        return items

    def files(self, item_id, kind):
        if kind not in self.kinds:
            return []

        # Retrieve torrent information by its ID.
        info = self.client.info(torrent_id=item_id)

        if not info:
            return []

        # Return metadata only; availability and download permissions
        # must be established separately.
        return [{
            "name": info.name or "",
            "size": info.size or "",
            "title": info.short_name or info.name or "",
            "license": "Unverified — permission required",
        }]