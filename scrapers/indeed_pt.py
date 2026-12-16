"""Indeed Portugal (pt.indeed.com).

O Indeed protege-se com Cloudflare e bloqueia frequentemente IPs de datacenter
(Streamlit Cloud). Tentamos aiohttp → cloudscraper → Playwright; em caso de
bloqueio, a interface oferece o link direto de pesquisa.
"""
from __future__ import annotations

import json
import re

from .base import BaseScraper, JobPosting, SearchQuery, clean_text, extract_cards, parse_date

_MOSAIC = re.compile(r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});\s*\n', re.S)


class IndeedScraper(BaseScraper):
    key = "indeed"
    name = "Indeed"
    homepage = "https://pt.indeed.com/"
    color = "#2557A7"
    cloud_friendly = False
    use_cloudscraper = True
    SEARCH = "https://pt.indeed.com/jobs"
    JOB_HREF = r"/(rc/clk|viewjob|pagead/clk|company/[^/]+/jobs/)[^\"']*(jk=|-[0-9a-f]{16})"
    nota = "Bloqueia frequentemente servidores cloud — use o link direto."

    def _params(self, q: SearchQuery) -> dict:
        p = {"q": q.keyword, "l": q.location_hint, "sort": "date"}
        if q.dias:
            p["fromage"] = min(q.dias, 14) if q.dias > 1 else 1
        if q.regime == "Teletrabalho":
            p["sc"] = "0kf:attr(DSQF7);"  # filtro "remoto" do Indeed
        return p

    def search_url(self, q: SearchQuery) -> str:
        p = self._params(q)
        return f"{self.SEARCH}?" + "&".join(f"{k}={self.enc(str(v))}" for k, v in p.items() if v != "")

    async def search(self, q: SearchQuery, session):
        html = await self.fetch(session, self.SEARCH, self._params(q))
        m = _MOSAIC.search(html)
        if m:
            try:
                data = json.loads(m.group(1))
                results = data["metaData"]["mosaicProviderJobCardsModel"]["results"]
                return [self._from_mosaic(r) for r in results]
            except (KeyError, ValueError):
                pass
        return extract_cards(html, self.homepage, self.JOB_HREF, self.name,
                             title_selector="h2.jobTitle, h2 span[title], h2")

    def _from_mosaic(self, r: dict) -> JobPosting:
        sal = (r.get("salarySnippet") or {}).get("text", "") or (r.get("extractedSalary") or {}).get("max", "")
        snippet = clean_text(r.get("snippet", ""))
        regime = (r.get("remoteWorkModel") or {}).get("text", "")
        return JobPosting(
            titulo=r.get("displayTitle") or r.get("title", ""),
            url=f"https://pt.indeed.com/viewjob?jk={r.get('jobkey')}",
            portal=self.name,
            empresa=r.get("company", ""),
            localizacao=r.get("formattedLocation", ""),
            salario_texto=str(sal),
            data_publicacao=parse_date(r.get("pubDate") or r.get("formattedRelativeTime")),
            descricao=f"{regime} {' '.join(r.get('jobTypes') or [])} {snippet}",
        )
