"""Expresso Emprego (expressoemprego.pt) — ofertas qualificadas / quadros médios-superiores."""
from __future__ import annotations

from .base import BaseScraper, SearchQuery, extract_cards


class ExpressoEmpregoScraper(BaseScraper):
    key = "expresso_emprego"
    name = "Expresso Emprego"
    homepage = "https://expressoemprego.pt/"
    color = "#C8102E"
    SEARCH = "https://expressoemprego.pt/ofertas-emprego"
    JOB_HREF = r"/(ofertas?-emprego|oferta|emprego)/[\w%-]+/?\d*|/ofertas?/\d+"

    def search_url(self, q: SearchQuery) -> str:
        return f"{self.SEARCH}?q={self.enc(q.keyword)}&local={self.enc(q.location_hint)}"

    async def search(self, q: SearchQuery, session):
        html = await self.fetch(session, self.SEARCH, {"q": q.keyword, "local": q.location_hint})
        jobs = extract_cards(html, self.homepage, self.JOB_HREF, self.name,
                             title_selector="h2, h3, [class*=title]")
        # descarta links de categorias/listagens (sem dígitos nem slug longo)
        return [j for j in jobs if any(ch.isdigit() for ch in j.url) or j.url.count("-") >= 3]
