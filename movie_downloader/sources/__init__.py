"""
Search sources. Each source is one file in this folder and one line in SOURCES.

Only add sites whose content you are allowed to download: public domain,
Creative Commons, or shared with the rights holder's permission.

A source is a class with:

    name    short id used by the app, e.g. "archive"
    label   name shown on the page
    kinds   what it can search: any of "movies", "music"

    search(query, kind) -> list of results, each a dict:
        id       whatever files() needs to find this item again
        title    str
        creator  str, may be ""
        year     int or None
        license  str shown to you before downloading, may be ""
        page     https link to the item's web page, may be ""

    files(item_id, kind) -> list of downloadable files, each a dict:
        name     label shown on the page
        url      http(s) or magnet: link, passed to aria2c
        size     bytes, 0 if unknown
        length   seconds, 0 if unknown
        title    track title for music, may be ""
        artist   artist for music, may be ""

Raise SourceError with a readable message when something goes wrong.
"""

from .base import SourceError
from .internet_archive import InternetArchive
from .source_py1337x import Py1337xSource

SOURCES = {source.name: source for source in (InternetArchive(), Py1337xSource(),)}

__all__ = ["SOURCES", "SourceError", "get_source"]


def get_source(name, kind):
    source = SOURCES.get(name)
    if not source or kind not in source.kinds:
        raise SourceError("That source cannot search this category")
    return source
