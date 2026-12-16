"""Agregadores e portais complementares:

* LinkedIn Jobs — endpoint público "guest" (sem login)
* Landing.jobs — API pública JSON
* Alerta Emprego — HTML da pesquisa (``li.job-listing``)
* Carga de Trabalhos — feed XML do WP Job Manager (cargadetrabalhos.pt)
* Links extra (Google Jobs, Glassdoor) usados apenas no Radar de Busca Direta
"""
from __future__ import annotations

import asyncio
import re

from bs4 import BeautifulSoup

from .base import BaseScraper, BlockedError, JobPosting, SearchQuery, clean_text, parse_date


# --------------------------------------------------------------------------- #
# LinkedIn (guest API)
# --------------------------------------------------------------------------- #
class LinkedInScraper(BaseScraper):
    key = "linkedin"
    name = "LinkedIn"
    homepage = "https://www.linkedin.com/jobs/"
    color = "#0A66C2"
    cloud_friendly = False
    GUEST = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    nota = "Endpoint público com limite de pedidos (HTTP 429) — use o link direto se bloquear."

    _WT = {"Presencial": "1", "Teletrabalho": "2", "Híbrido": "3"}
    _JT = {"Tempo Inteiro": "F", "Part-Time": "P", "Prestação de Serviços": "C",
           "Termo Certo": "T", "Estágio Profissional": "I"}

    def _params(self, q: SearchQuery, start: int = 0) -> dict:
        loc = f"{q.location_hint}, Portugal" if q.location_hint else "Portugal"
        p = {"keywords": q.keyword, "location": loc, "start": start, "sortBy": "DD"}
        if q.dias:
            p["f_TPR"] = f"r{q.dias * 86400}"
        if q.regime in self._WT:
            p["f_WT"] = self._WT[q.regime]
        jt = [self._JT[c] for c in q.contratos if c in self._JT]
        if jt:
            p["f_JT"] = ",".join(jt)
        return p

    def search_url(self, q: SearchQuery) -> str:
        p = self._params(q)
        p.pop("start")
        return "https://www.linkedin.com/jobs/search/?" + "&".join(f"{k}={self.enc(str(v))}" for k, v in p.items())

    async def search(self, q: SearchQuery, session):
        jobs: list[JobPosting] = []
        for start in range(0, 60, 10):  # o endpoint guest devolve 10 cartões por pedido
            try:
                page = self.parse(await self.fetch(session, self.GUEST, self._params(q, start)))
            except BlockedError:
                if jobs:  # 429 a meio da paginação: mantém o que já foi recolhido
                    break
                raise
            new = [j for j in page if j.url not in {x.url for x in jobs}]
            jobs.extend(new)
            if not new or len(jobs) >= q.max_por_portal:
                break
            await asyncio.sleep(0.4)  # cortesia: reduz o risco de HTTP 429
        return jobs

    def parse(self, html: str) -> list[JobPosting]:
        soup = BeautifulSoup(html, "lxml")
        out = []
        for card in soup.select("div.base-search-card, div.job-search-card, li"):
            a = card.select_one("a.base-card__full-link, a[href*='/jobs/view/']")
            title = card.select_one(".base-search-card__title, h3")
            if not a or not title:
                continue
            t = card.find("time")
            sal = card.select_one(".job-search-card__salary-info")
            out.append(JobPosting(
                titulo=title.get_text(" "),
                url=a["href"].split("?")[0],
                portal=self.name,
                empresa=clean_text((card.select_one(".base-search-card__subtitle, h4") or a).get_text(" ")),
                localizacao=clean_text((card.select_one(".job-search-card__location") or card).get_text(" ")
                                       if card.select_one(".job-search-card__location") else ""),
                salario_texto=sal.get_text(" ") if sal else "",
                data_publicacao=parse_date(t.get("datetime") if t else None),
            ))
        # remove duplicados (li + div aninhados)
        uniq = {j.url: j for j in out}
        return list(uniq.values())


# --------------------------------------------------------------------------- #
# Landing.jobs (API pública)
# --------------------------------------------------------------------------- #
_LANDING_CITY = {"Lisbon": "Lisboa", "Oporto": "Porto", "Braga": "Braga", "Coimbra": "Coimbra",
                 "Aveiro": "Aveiro", "Faro": "Faro", "Setubal": "Setúbal"}


class LandingJobsScraper(BaseScraper):
    key = "landing_jobs"
    name = "Landing.jobs"
    homepage = "https://landing.jobs/"
    color = "#2E2A72"
    API = "https://landing.jobs/api/v1/jobs"

    def search_url(self, q: SearchQuery) -> str:
        return f"https://landing.jobs/jobs?q={self.enc(q.keyword)}&countries=PT"

    async def search(self, q: SearchQuery, session):
        jobs = []
        for offset in (0, 50, 100):
            data = await self.fetch_json(session, self.API, {"limit": 50, "offset": offset})
            if isinstance(data, dict):
                data = data.get("jobs") or data.get("data") or []
            if not data:
                break
            for r in data:
                paises = {(l.get("country_code") or "").upper() for l in r.get("locations") or []}
                if paises and "PT" not in paises and not r.get("remote"):
                    continue
                jobs.append(self._from_api(r))
            if len(data) < 50:
                break
        return jobs

    def _from_api(self, r: dict) -> JobPosting:
        url = r.get("url") or f"https://landing.jobs/jobs/{r.get('id')}"
        m = re.search(r"/at/([^/]+)/", url)
        empresa = m.group(1).replace("-", " ").title() if m else ""
        lo, hi = r.get("gross_salary_low"), r.get("gross_salary_high")
        sal = ""
        if lo:
            sal = f"{lo} - {hi or lo} € anual"
        return JobPosting(
            titulo=r.get("title", ""),
            url=url,
            portal=self.name,
            empresa=empresa,
            localizacao=", ".join(_LANDING_CITY.get(l.get("city"), l.get("city") or "")
                                  for l in r.get("locations") or [] if (l.get("country_code") or "PT") == "PT"),
            regime="Teletrabalho" if r.get("remote") else "Não indicado",
            salario_texto=sal,
            data_publicacao=parse_date(r.get("published_at") or r.get("created_at")),
            descricao=f"{r.get('type', '')} {clean_text(r.get('role_description', ''))}",
            setor="Tecnologia & IT",
        )


# --------------------------------------------------------------------------- #
# Alerta Emprego (HTML — validado 12/2026)
# --------------------------------------------------------------------------- #
class AlertaEmpregoScraper(BaseScraper):
    """``/ver-ofertas-empregos?q=`` → ``li.job-listing`` com ``a.job-title``,
    ``.job-company``, ``.job-region`` e ``.job-short``. Não mostra data de publicação."""

    key = "alerta_emprego"
    name = "Alerta Emprego"
    homepage = "https://www.alertaemprego.pt/"
    color = "#E4572E"
    SEARCH = "https://www.alertaemprego.pt/ver-ofertas-empregos"

    def search_url(self, q: SearchQuery) -> str:
        termo = " ".join(x for x in (q.keyword, q.location_hint) if x)
        return f"{self.SEARCH}?q={self.enc(termo)}"

    def parse(self, html: str) -> list[JobPosting]:
        soup = BeautifulSoup(html, "lxml")
        jobs = []
        for li in soup.select("li.job-listing"):
            a = li.select_one("a.job-title[href]")
            if not a:
                continue
            meta = clean_text((li.select_one(".job-meta") or li).get_text(" "))
            jobs.append(JobPosting(
                titulo=a.get_text(" "),
                url="https://www.alertaemprego.pt" + a["href"].split("?")[0] if a["href"].startswith("/") else a["href"],
                portal=self.name,
                empresa=clean_text((li.select_one(".job-company") or a).get_text(" ")) if li.select_one(".job-company") else "",
                localizacao=clean_text(li.select_one(".job-region").get_text(" ")) if li.select_one(".job-region") else "",
                descricao=f"{meta} · {clean_text((li.select_one('.job-short') or a).get_text(' '))}",
            ))
        return jobs

    async def search(self, q: SearchQuery, session):
        termo = " ".join(x for x in (q.keyword, q.location_hint) if x)
        jobs: list[JobPosting] = []
        for page in (1, 2, 3):
            params = {"q": termo} | ({"page": page} if page > 1 else {})
            found = self.parse(await self.fetch(session, self.SEARCH, params))
            jobs.extend(found)
            if len(found) < 10 or len(jobs) >= q.max_por_portal:
                break
        return list({j.url: j for j in jobs}.values())


# --------------------------------------------------------------------------- #
# Carga de Trabalhos (WP Job Manager — feed próprio)
# --------------------------------------------------------------------------- #
_ITEM = re.compile(r"<job-list-item>(.*?)</job-list-item>", re.S)


def _xml_field(block: str, tag: str) -> str:
    """Lê <tag>…</tag> tolerando CDATA malformado (``]>`` em vez de ``]]>``)."""
    m = re.search(rf"<{tag}>(.*?)</{tag}>", block, re.S)
    if not m:
        return ""
    val = re.sub(r"^<!\[CDATA\[|\]\]?>$", "", m.group(1).strip())
    return clean_text(val)


class CargaDeTrabalhosScraper(BaseScraper):
    """Portal de comunicação, design, marketing e audiovisual. Mudou para
    ``cargadetrabalhos.pt``; o feed ``?feed=job_feed`` usa XML próprio."""

    key = "carga_trabalhos"
    name = "Carga de Trabalhos"
    homepage = "https://cargadetrabalhos.pt/"
    color = "#7A4EAB"
    FEED = "https://cargadetrabalhos.pt/"

    def search_url(self, q: SearchQuery) -> str:
        return (f"https://cargadetrabalhos.pt/ofertas/?search_keywords={self.enc(q.keyword)}"
                f"&search_location={self.enc(q.location_hint)}")

    def parse(self, xml: str) -> list[JobPosting]:
        jobs = []
        for block in _ITEM.findall(xml):
            jobs.append(JobPosting(
                titulo=_xml_field(block, "title"), url=_xml_field(block, "link"), portal=self.name,
                empresa=_xml_field(block, "company"), localizacao=_xml_field(block, "job_address"),
                data_publicacao=parse_date(_xml_field(block, "pubDate")),
                descricao=f"{_xml_field(block, 'job_type')} · {_xml_field(block, 'job_category')} · "
                          f"{_xml_field(block, 'description')}",
            ))
        return jobs

    async def search(self, q: SearchQuery, session):
        xml = await self.fetch(session, self.FEED, {"feed": "job_feed", "search_keywords": q.keyword,
                                                    "search_location": q.location_hint},
                               accept="application/rss+xml,application/xml,*/*")
        return self.parse(xml)


# --------------------------------------------------------------------------- #
# Links extra (sem coleta) para o Radar de Busca Direta
# --------------------------------------------------------------------------- #
def extra_links(q: SearchQuery) -> list[tuple[str, str, str]]:
    """[(nome, url, cor)] de pesquisas complementares."""
    from urllib.parse import quote_plus

    kw = quote_plus(q.keyword or "emprego")
    loc = quote_plus(q.location_hint or "Portugal")
    return [
        ("Google Jobs", f"https://www.google.com/search?q={kw}+emprego+{loc}&ibp=htl;jobs", "#4285F4"),
        ("Glassdoor PT", f"https://www.glassdoor.pt/Vaga/vagas.htm?sc.keyword={kw}&locKeyword={loc}", "#0CAA41"),
        ("Eurojobs / EURES", f"https://eures.europa.eu/eures-apps/searchengine/page/main?lang=pt#/search?keywordsEverywhere={kw}&locationCodes=pt", "#003399"),
    ]
