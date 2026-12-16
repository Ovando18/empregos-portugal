"""Net-Empregos (net-empregos.com) — maior portal generalista português.

HTML estático (ASP clássico) → requests/aiohttp + BeautifulSoup funciona bem
em servidores headless. Os anúncios têm URLs do tipo ``/12345678/titulo-da-vaga/``.
"""
from __future__ import annotations

from .base import BaseScraper, SearchQuery, extract_cards


class NetEmpregosScraper(BaseScraper):
    key = "net_empregos"
    name = "Net-Empregos"
    homepage = "https://www.net-empregos.com/"
    color = "#1F6FB2"
    SEARCH = "https://www.net-empregos.com/pesquisa-empregos.asp"
    JOB_HREF = r"(net-empregos\.com)?/\d{6,}/[\w-]+"

    def _params(self, q: SearchQuery, page: int = 1) -> dict:
        p = {"chaves": q.keyword, "cidade": q.location_hint, "categoria": 0, "zona": 0, "tipo": 0}
        if page > 1:
            p["page"] = page
        return p

    def search_url(self, q: SearchQuery) -> str:
        return (f"{self.SEARCH}?chaves={self.enc(q.keyword)}&cidade={self.enc(q.location_hint)}"
                "&categoria=0&zona=0&tipo=0")

    async def search(self, q: SearchQuery, session):
        jobs = []
        for page in (1, 2):
            html = await self.fetch(session, self.SEARCH, self._params(q, page))
            found = extract_cards(html, self.homepage, self.JOB_HREF, self.name,
                                  title_selector="h2, h3, .job-title, .oferta-link")
            jobs.extend(found)
            if len(found) < 15 or len(jobs) >= q.max_por_portal:
                break
        return jobs
