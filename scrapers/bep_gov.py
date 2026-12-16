"""BEP — Bolsa de Emprego Público (bep.gov.pt).

O BEP é uma aplicação ASP.NET WebForms (pesquisa via postback). Lemos as
listagens públicas acessíveis por GET (ofertas mais recentes) e filtramos
localmente; o link direto abre o formulário oficial de pesquisa.
"""
from __future__ import annotations

from .base import BaseScraper, SearchQuery, extract_cards


class BEPScraper(BaseScraper):
    key = "bep"
    name = "BEP"
    homepage = "https://www.bep.gov.pt/"
    color = "#0B3D91"
    LISTINGS = (
        "https://www.bep.gov.pt/pages/oferta/Oferta_Pesquisa.aspx",
        "https://www.bep.gov.pt/pages/oferta/Oferta_Listagem.aspx",
        "https://www.bep.gov.pt/",
    )
    JOB_HREF = r"Oferta_Detalhe\.aspx\?.*(Cod|Id)"
    nota = "Pesquisa oficial é por formulário; são lidas as listagens públicas mais recentes."

    def search_url(self, q: SearchQuery) -> str:
        return self.LISTINGS[0]

    async def search(self, q: SearchQuery, session):
        jobs, last_exc = [], None
        for url in self.LISTINGS:
            try:
                html = await self.fetch(session, url)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                continue
            jobs = extract_cards(html, url, self.JOB_HREF, self.name, title_selector="td, h3, span")
            if jobs:
                break
        if not jobs and last_exc:
            raise last_exc
        for j in jobs:
            j.setor = "Setor Público"
            if not j.empresa:
                j.empresa = "Administração Pública"
        return jobs
