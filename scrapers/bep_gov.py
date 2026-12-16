"""BEP — Bolsa de Emprego Público (bep.gov.pt).

Aplicação ASP.NET WebForms: a pesquisa é um *postback* (``__VIEWSTATE``).
Reproduzimos o fluxo do browser: GET do formulário → POST "Pesquisar" →
POST para 50 registos/página → POST "Page$N". Grelha validada em 12/2026:
Código | Tipo Oferta | Vínculo | Carreira | Categoria | Distrito | Organismo |
Habilitações | Data Limite.
"""
from __future__ import annotations

from datetime import datetime

from bs4 import BeautifulSoup

from .base import BaseScraper, JobPosting, SearchQuery, clean_text

_P = "ctl00$ctl00$FormMasterContentPlaceHolder$ContentPlaceHolder1$"


def _form_state(soup: BeautifulSoup) -> dict:
    form: dict[str, str] = {}
    for el in soup.select("form input"):
        n = el.get("name")
        if n and el.get("type") not in ("submit", "image", "checkbox", "button"):
            form[n] = el.get("value", "")
    for sel in soup.select("form select"):
        if sel.get("name"):
            opt = sel.find("option", selected=True) or sel.find("option")
            form[sel["name"]] = opt.get("value", "") if opt else ""
    return form


class BEPScraper(BaseScraper):
    key = "bep"
    name = "BEP"
    homepage = "https://www.bep.gov.pt/"
    color = "#0B3D91"
    timeout = 25.0
    URL = "https://www.bep.gov.pt/pages/oferta/Oferta_Pesquisa.aspx"
    nota = "Pesquisa oficial via formulário ASP.NET (reproduzido automaticamente)."
    MAX_PAGES = 4

    def search_url(self, q: SearchQuery) -> str:
        return self.URL

    def parse(self, html: str) -> list[JobPosting]:
        soup = BeautifulSoup(html, "lxml")
        jobs = []
        for a in soup.select("a[id$='_btnDetalhes']"):
            tds = [clean_text(td.get_text(" ")) for td in a.find_parent("tr").find_all("td")]
            if len(tds) < 9:
                continue
            codigo, tipo, vinculo, carreira, categoria, distrito, organismo, habil, limite = tds[:9]
            titulo = categoria if categoria and categoria != "Não aplicável" else carreira
            jobs.append(JobPosting(
                titulo=f"{titulo} — {tipo}",
                url=f"{self.URL}#{codigo}",  # o detalhe é um postback; o código identifica a oferta
                portal=self.name, empresa=organismo, localizacao=distrito,
                descricao=(f"Código {codigo} · {vinculo} · Carreira: {carreira} · Habilitações: {habil} · "
                           f"Candidaturas até {limite}"),
                setor="Setor Público",
            ))
        return jobs

    async def search(self, q: SearchQuery, session):
        page = BeautifulSoup(await self.fetch(session, self.URL), "lxml")
        form = _form_state(page) | {f"{_P}ucSearch": "Pesquisar"}
        html = await self.fetch(session, self.URL, method="POST", data=form)
        # 50 registos por página
        form = _form_state(BeautifulSoup(html, "lxml")) | {"__EVENTTARGET": f"{_P}ddlNReg", f"{_P}ddlNReg": "50"}
        html = await self.fetch(session, self.URL, method="POST", data=form)
        jobs = self.parse(html)
        for n in range(2, self.MAX_PAGES + 1):
            if len(jobs) < 50 * (n - 1):
                break
            form = _form_state(BeautifulSoup(html, "lxml")) | {
                "__EVENTTARGET": f"{_P}GvOfertaGestao", "__EVENTARGUMENT": f"Page${n}"}
            html = await self.fetch(session, self.URL, method="POST", data=form)
            jobs.extend(self.parse(html))
        for j in jobs:
            j.contratos = ["Termo Incerto / Efetivo"] if "indeterminado" in j.descricao.lower() else (
                ["Termo Certo"] if "termo certo" in j.descricao.lower() else [])
            j.data_publicacao = None
        return list({j.url: j for j in jobs}.values())
