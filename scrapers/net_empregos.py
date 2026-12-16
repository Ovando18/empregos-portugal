"""Net-Empregos (net-empregos.com) — maior portal generalista português.

HTML estático (ASP clássico). O site exige o cookie ``nechk=1`` (verificação JS
trivial que apenas o define) — enviamo-lo diretamente.
Estrutura (validada em 12/2026): ``div.job-item`` > ``a.oferta-link`` (título),
``img[alt]`` (empresa), ``div.job-ad-item li`` (data, local, categoria).
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .base import BaseScraper, JobPosting, SearchQuery, clean_text, extract_cards, parse_date

_DATE = re.compile(r"\b\d{2}-\d{2}-\d{4}\b")


class NetEmpregosScraper(BaseScraper):
    key = "net_empregos"
    name = "Net-Empregos"
    homepage = "https://www.net-empregos.com/"
    color = "#1F6FB2"
    extra_headers = {"Cookie": "nechk=1"}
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

    def parse(self, html: str) -> list[JobPosting]:
        soup = BeautifulSoup(html, "lxml")
        jobs = []
        for item in soup.select("div.job-item"):
            a = item.select_one("h2 a.oferta-link, a.oferta-link")
            if not a or not a.get("href"):
                continue
            img = item.select_one("img[alt]")
            lis = [clean_text(li.get_text(" ")) for li in item.select(".job-ad-item li")]
            data = next((l for l in lis if _DATE.search(l)), "")
            pin = item.select_one(".job-ad-item i.flaticon-pin")
            local = clean_text(pin.parent.get_text(" ")) if pin else ""
            tag = item.select_one(".job-ad-item i.fa-tags")
            categoria = clean_text(tag.parent.get_text(" ")) if tag else ""
            jobs.append(JobPosting(
                titulo=a.get_text(" "), url=self.homepage.rstrip("/") + a["href"] if a["href"].startswith("/") else a["href"],
                portal=self.name, empresa=img["alt"] if img else "", localizacao=local,
                data_publicacao=parse_date(data), descricao=f"{categoria} · {' · '.join(lis)}",
            ))
        if not jobs:  # layout mudou → heurística genérica
            jobs = extract_cards(html, self.homepage, self.JOB_HREF, self.name)
        return list({j.url: j for j in jobs}.values())

    async def search(self, q: SearchQuery, session):
        jobs: list[JobPosting] = []
        for page in (1, 2, 3):
            found = self.parse(await self.fetch(session, self.SEARCH, self._params(q, page)))
            jobs.extend(found)
            if len(found) < 15 or len(jobs) >= q.max_por_portal:
                break
        return jobs
