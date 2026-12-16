"""IEFP Online (iefponline.iefp.pt) — ofertas do Instituto do Emprego e Formação Profissional.

Protegido por um desafio JavaScript F5 BIG-IP ASM ("TSPD"): pedidos HTTP simples
recebem a página de desafio (detetada e reportada como "bloqueado"). Com
``ENABLE_PLAYWRIGHT=1`` o Chromium headless resolve o desafio. Sem isso, a
interface oferece o link direto. Estágios ATIVAR.PT → "Estágio Profissional".
"""
from __future__ import annotations

from .base import BaseScraper, SearchQuery, extract_cards


class IEFPScraper(BaseScraper):
    key = "iefp"
    name = "IEFP"
    homepage = "https://iefponline.iefp.pt/"
    color = "#00843D"
    timeout = 20.0
    SEARCH_URLS = (
        "https://iefponline.iefp.pt/IEFP/pesquisas/search.do",
        "https://iefponline.iefp.pt/IEFP/pesquisas/pesquisaOfertas.do",
        "https://iefponline.iefp.pt/IEFP/index.jsp",
    )
    JOB_HREF = r"(detalheOferta|ofertaDetalhe|oferta[_/]?\w*\.do\?|/ofertas?/\d+|idOferta=|ofertaId=)"
    nota = "Protegido por desafio anti-bot JS (F5) — requer Playwright ou link direto."
    cloud_friendly = False

    def search_url(self, q: SearchQuery) -> str:
        return "https://iefponline.iefp.pt/IEFP/pesquisas/search.do"

    async def search(self, q: SearchQuery, session):
        last_exc = None
        for url in self.SEARCH_URLS:
            try:
                html = await self.fetch(session, url, {"keyword": q.keyword} if "search" in url else None)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                continue
            jobs = extract_cards(html, url, self.JOB_HREF, self.name, title_selector="h3, h4, strong")
            if jobs:
                for j in jobs:
                    if "estag" in j.titulo.lower():
                        j.contratos.append("Estágio Profissional")
                return jobs
        if last_exc:
            raise last_exc
        return []
