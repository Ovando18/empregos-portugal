"""ITJobs (itjobs.pt) — Tecnologia & Engenharia.

1. API oficial (``https://api.itjobs.pt/job/search.json``) quando existir a chave
   gratuita ``ITJOBS_API_KEY`` (variável de ambiente ou ``st.secrets``).
2. Caso contrário, scraping da página pública de pesquisa (``/emprego?q=``).
"""
from __future__ import annotations

import os

from .base import BaseScraper, JobPosting, SearchQuery, clean_text, extract_cards, parse_date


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
        html = await self.fetch(session, self.SEARCH, {"q": q.keyword})
        return extract_cards(html, self.homepage, self.JOB_HREF, self.name,
                             title_selector="a.title, h2, h3, .title")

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
