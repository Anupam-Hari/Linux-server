from py1337x.py1337x import Py1337x
from py1337x import config, models, parser
from typing import Dict, Literal, Optional
from playwright.sync_api import sync_playwright
from addict import Dict
import os

class MyPy1337x(Py1337x):
    def __init__(
        self,
        base_url: str = config.default_base_url,
        cloudscraper_kwargs: Dict = {},
        requests_kwargs: Dict = {}
    ):
        super().__init__(
            base_url=base_url,
            cloudscraper_kwargs=cloudscraper_kwargs,
            requests_kwargs=requests_kwargs
        )

    def search(
        self,
        query: str,
        page: int = 1,
        category: Optional[str] = None,
        sort_by: Optional[Literal["time", "size", "seeders", "leechers"]] = None,
        order: Literal["asc", "desc"] = "desc",
    ) -> models.TorrentResult:
        query = self.url_builder.sanitize_query(query)
        category = self.url_builder.sanitize_category(category)
        url = self.url_builder.build_search_url(query, page, category, sort_by, order)
        print(url)

        with sync_playwright() as p:
            proxy = os.environ.get("SEARCH_PROXY")
            browser = p.chromium.launch(
                headless=True,
                proxy={"server": proxy} if proxy else None,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage"
                ]
            )
            tab = browser.new_page()
            tab.goto(self.base_url, wait_until="networkidle")
            tab.goto(url, wait_until="networkidle")
            response = tab.content()
            browser.close()

        response = Dict({"content": response})

        return parser.torrent_parser(response, base_url=self.base_url, page=page)


    def info(self, link: Optional[str] = None, torrent_id: Optional[str] = None) -> models.TorrentInfo:
        """
        Retrieve information of a torrent.

        Args:
            link (Optional[str]): The URL to the torrent.
            torrent_id (Optional[str]): The torrent ID.

        Returns:
            Parsed torrent information.

        Raises:
            TypeError: If neither link nor torrent_id is provided, or if both are provided.
        """
        url = self.url_builder.build_info_url(link, torrent_id)
        with sync_playwright() as p:
            proxy = os.environ.get("SEARCH_PROXY")
            browser = p.chromium.launch(
                headless=True,
                proxy={"server": proxy} if proxy else None,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage"
                ]
            )
            page = browser.new_page()
            page.goto(self.base_url, wait_until="networkidle")
            page.goto(url, wait_until="networkidle")
            response = page.content()
            browser.close()

        response = Dict({"content": response})
        return parser.info_parser(response, base_url=self.base_url)
