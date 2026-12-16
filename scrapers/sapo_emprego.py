"""SAPO Emprego (emprego.sapo.pt)."""
from __future__ import annotations

from .base import BaseScraper, SearchQuery, extract_cards


class SapoEmpregoScraper(BaseScraper):
    key = "sapo_emprego"
    name = "SAPO Emprego"
    homepage = "https://emprego.sapo.pt/"
    color = "#5AA02C"
    SEARCH = "https://emprego.sapo.pt/offers"
    JOB_HREF = r"emprego\.sapo\.pt/(offers?|ofertas?|emprego)/[^?#]+|^/(offers?|ofertas?)/[^?#]+"

    def search_url(self, q: SearchQuery) -> str:
        return f"{self.SEARCH}?pesquisa={self.enc(q.keyword)}&local={self.enc(q.location_hint)}"

    async def search(self, q: SearchQuery, session):
        html = await self.fetch(session, self.SEARCH, {"pesquisa": q.keyword, "local": q.location_hint})
        return extract_cards(html, self.homepage, self.JOB_HREF, self.name,
                             title_selector="h2, h3, .title, [class*=title]")
