"""Helpers shared by search sources."""

import json
from urllib.request import Request, urlopen

USER_AGENT = "HomeMediaAdder/1.0 (self-hosted personal app)"


class SourceError(Exception):
    pass


def get_json(url):
    try:
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
            return json.load(response)
    except (OSError, ValueError) as error:
        raise SourceError(f"The search site did not answer properly: {error}")
