"""ITJobs (itjobs.pt) — Tecnologia & Engenharia.

1. API oficial (``https://api.itjobs.pt/job/search.json``) quando existir a chave
   gratuita ``ITJOBS_API_KEY`` (variável de ambiente ou ``st.secrets``).
2. Caso contrário, scraping da página pública de pesquisa (``/emprego?q=``).
"""
from __future__ import annotations

import os

from datetime import datetime

from bs4 import BeautifulSoup

from .base import BaseScraper, JobPosting, SearchQuery, clean_text, extract_cards, parse_date

_MESES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6, "jul": 7, "ago": 8,
          "set": 9, "out": 10, "nov": 11, "dez": 12}


class ITJobsScraper(BaseScraper):
    key = "itjobs"
    name = "ITJobs"
    homepage = "https://www.itjobs.pt/"
    color = "#F28C28"
    API = "https://api.itjobs.pt/job/search.json"
    SEARCH = "https://www.itjobs.pt/emprego"
    JOB_HREF = r"itjobs\.pt/oferta/\d+|^/oferta/\d+"

    def search_url(self, q: SearchQuery) -> str:
        return f"{self.SEARCH}?q={self.enc(q.keyword)}"

    @staticmethod
    def _api_key() -> str:
        key = os.getenv("ITJOBS_API_KEY", "")
        if not key:
            try:
                import streamlit as st
                key = st.secrets.get("ITJOBS_API_KEY", "")
            except Exception:  # noqa: BLE001 - sem secrets.toml
                key = ""
        return key

    async def search(self, q: SearchQuery, session):
        key = self._api_key()
        if key:
            data = await self.fetch_json(session, self.API, {"api_key": key, "q": q.keyword, "limit": 60})
            return [self._from_api(r) for r in data.get("results", [])]
        jobs: list[JobPosting] = []
        for page in (1, 2, 3):
            params = {"q": q.keyword} | ({"page": page} if page > 1 else {})
            found = self.parse(await self.fetch(session, self.SEARCH, params))
            jobs.extend(found)
            if len(found) < 15 or len(jobs) >= q.max_por_portal:
                break
        return list({j.url: j for j in jobs}.values())

    def parse(self, html: str) -> list[JobPosting]:
        """Estrutura (12/2026): ``div.block`` por dia (``.d-d``/``.d-m``) com ``li``:
        ``a.title``, ``.list-name`` (empresa), ``.list-details`` (local · regime)."""
        soup = BeautifulSoup(html, "lxml")
        now = datetime.now()
        jobs = []
        for block in soup.select("div.block"):
            dd, dm = block.select_one(".d-d"), block.select_one(".d-m")
            data = None
            if dd and dm and dm.get_text(strip=True)[:3].lower() in _MESES:
                try:
                    data = datetime(now.year, _MESES[dm.get_text(strip=True)[:3].lower()], int(dd.get_text(strip=True)))
                    if data > now:
                        data = data.replace(year=now.year - 1)
                except ValueError:
                    data = None
            for li in block.select("ul.listing > li"):
                a = li.select_one("a.title[href]")
                if not a:
                    continue
                det = clean_text((li.select_one(".list-details") or li).get_text(" "))
                regime = next((r for r in ("Híbrido", "Remoto", "Presencial") if r.lower() in det.lower()), "")
                local = clean_text(det.replace(regime, "")) if regime else det
                jobs.append(JobPosting(
                    titulo=a.get("title") or a.get_text(" "),
                    url="https://www.itjobs.pt" + a["href"] if a["href"].startswith("/") else a["href"],
                    portal=self.name,
                    empresa=clean_text((li.select_one(".list-name") or a).get_text(" ")) if li.select_one(".list-name") else "",
                    localizacao=local, data_publicacao=data,
                    regime={"Remoto": "Teletrabalho"}.get(regime, regime or "Não indicado"),
                    descricao=det, setor="Tecnologia & IT",
                ))
        if not jobs:
            jobs = extract_cards(html, self.homepage, self.JOB_HREF, self.name, title_selector="a.title")
        return jobs

    def _from_api(self, r: dict) -> JobPosting:
        locs = ", ".join(l.get("name", "") for l in r.get("locations") or [])
        tipos = " ".join(t.get("name", "") for t in r.get("types") or [])
        regime = "Teletrabalho" if r.get("allowRemote") else "Não indicado"
        return JobPosting(
            titulo=r.get("title", ""),
            url=f"https://www.itjobs.pt/oferta/{r.get('id')}/{r.get('slug', '')}",
            portal=self.name,
            empresa=(r.get("company") or {}).get("name", ""),
            localizacao=locs,
            regime=regime,
            salario_texto=str(r.get("wage") or ""),
            data_publicacao=parse_date(r.get("publishedAt") or r.get("updatedAt")),
            descricao=f"{tipos} {clean_text(r.get('body', ''))}",
            setor="Tecnologia & IT",
        )
