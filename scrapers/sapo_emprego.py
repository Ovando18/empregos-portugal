"""SAPO Emprego (emprego.sapo.pt).

A página de resultados embute as ofertas em JSON no atributo ``:offers='[...]'``
do componente Vue — muito mais fiável do que o HTML: traz empresa, distrito,
localidade, horário, teletrabalho e data. Fallback: sitemap ``/offers.xml``.
"""
from __future__ import annotations

import html as htmlmod
import json
import re

from .base import BaseScraper, JobPosting, SearchQuery, clean_text, parse_date, strip_accents

_OFFERS = re.compile(r":offers='(\[.*?\])'", re.S)


class SapoEmpregoScraper(BaseScraper):
    key = "sapo_emprego"
    name = "SAPO Emprego"
    homepage = "https://emprego.sapo.pt/"
    color = "#5AA02C"
    SEARCH = "https://emprego.sapo.pt/offers"

    def _params(self, q: SearchQuery, page: int = 1) -> dict:
        p = {"pesquisa": q.keyword}
        if q.location_hint and len(q.distritos) == 1:
            p["local"] = re.sub(r"[^a-z0-9]+", "-", strip_accents(q.location_hint)).strip("-")
        if page > 1:
            p["page"] = page
        return p

    def search_url(self, q: SearchQuery) -> str:
        return f"{self.SEARCH}?" + "&".join(f"{k}={self.enc(str(v))}" for k, v in self._params(q).items())

    def parse(self, page_html: str) -> list[JobPosting]:
        m = _OFFERS.search(page_html)
        if not m:
            return []
        jobs = []
        for r in json.loads(htmlmod.unescape(m.group(1))):
            local = ", ".join(x for x in (r.get("location"), r.get("job_municipality"), r.get("job_district")) if x)
            empresa = r.get("company_name") or ("Empresa confidencial" if r.get("anonymous") else
                                                (r.get("company_canonical") or "").replace("-", " ").title())
            jobs.append(JobPosting(
                titulo=r.get("offer_name", ""),
                url=r.get("link") or f"{self.SEARCH}/{r.get('canonical')}?id={r.get('id')}",
                portal=self.name,
                empresa=empresa,
                localizacao=local,
                regime="Teletrabalho" if r.get("remote_work") else "Não indicado",
                data_publicacao=parse_date(r.get("publication_date")),
                descricao=f"{r.get('job_work_hours') or ''} · {clean_text(r.get('job_description') or '')}",
            ))
        return jobs

    async def search(self, q: SearchQuery, session):
        jobs: list[JobPosting] = []
        for page in (1, 2, 3, 4):
            found = self.parse(await self.fetch(session, self.SEARCH, self._params(q, page)))
            jobs.extend(found)
            if not found or len(jobs) >= q.max_por_portal:
                break
        return jobs
