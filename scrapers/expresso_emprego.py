"""Expresso Emprego (expressoemprego.pt) — ofertas qualificadas / quadros médios-superiores.

Pesquisa por URL amigável ``/emprego/pesquisa/<termo>`` (validado 12/2026).
Cada resultado é um ``div.resultadosBox`` com ``h3 a`` (título), ``h4`` (empresa),
data ``dd.mm.aaaa`` e localização.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from .base import BaseScraper, JobPosting, SearchQuery, clean_text, parse_date

_DATE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")


class ExpressoEmpregoScraper(BaseScraper):
    key = "expresso_emprego"
    name = "Expresso Emprego"
    homepage = "https://expressoemprego.pt/"
    color = "#C8102E"

    def _url(self, q: SearchQuery) -> str:
        termo = " ".join(x for x in (q.keyword, q.location_hint) if x).strip()
        if termo:
            return f"https://expressoemprego.pt/emprego/pesquisa/{quote(termo)}"
        return "https://expressoemprego.pt/ofertas-emprego?order=data"

    def search_url(self, q: SearchQuery) -> str:
        return self._url(q)

    def parse(self, html: str) -> list[JobPosting]:
        soup = BeautifulSoup(html, "lxml")
        jobs = []
        for box in soup.select("div.resultadosBox"):
            a = box.select_one("h3 a[href]")
            if not a:
                continue
            h4 = box.select_one("h4")
            parts = [p for p in (clean_text(x) for x in box.get_text("|").split("|")) if p]
            m = _DATE.search(" ".join(parts))
            data = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""
            local = ""
            if m:  # localização = 1.º segmento após a data que não seja "Referência"
                idx = next((i for i, p in enumerate(parts) if _DATE.search(p)), -1)
                for p in parts[idx + 1: idx + 4]:
                    if not p.lower().startswith("refer") and not p.isdigit():
                        local = p
                        break
            desc = parts[-2] if len(parts) > 6 else ""
            href = a["href"]
            jobs.append(JobPosting(
                titulo=a.get_text(" ") or a.get("title", ""),
                url=href if href.startswith("http") else "https://expressoemprego.pt" + href,
                portal=self.name, empresa=h4.get_text(" ") if h4 else "", localizacao=local,
                data_publicacao=parse_date(data), descricao=desc,
            ))
        return jobs

    async def search(self, q: SearchQuery, session):
        base = self._url(q)
        jobs: list[JobPosting] = []
        for page in (1, 2, 3):
            params = {"page": page} if page > 1 else None
            found = self.parse(await self.fetch(session, base, params))
            jobs.extend(found)
            if len(found) < 15 or len(jobs) >= q.max_por_portal:
                break
        return list({j.url: j for j in jobs}.values())
