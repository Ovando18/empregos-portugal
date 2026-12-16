"""Agregadores e portais complementares:

* LinkedIn Jobs — endpoint público "guest" (sem login)
* Landing.jobs — API pública JSON
* Alerta Emprego — feed RSS (WordPress) + fallback HTML
* Carga de Trabalhos — feed RSS (WordPress) + fallback HTML
* Links extra (Google Jobs, Glassdoor) usados apenas no Radar de Busca Direta
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .base import (BaseScraper, JobPosting, SearchQuery, clean_text, extract_cards,
                   jobs_from_feed, parse_date)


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
        for start in (0, 25):
            html = await self.fetch(session, self.GUEST, self._params(q, start))
            page = self.parse(html)
            jobs.extend(page)
            if len(page) < 20:
                break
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
                if (r.get("country_code") or "PT").upper() != "PT" and not r.get("remote"):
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
            localizacao=r.get("city") or r.get("country_name") or "",
            regime="Teletrabalho" if r.get("remote") else "Não indicado",
            salario_texto=sal,
            data_publicacao=parse_date(r.get("published_at") or r.get("created_at")),
            descricao=f"{r.get('type', '')} {clean_text(r.get('role_description', ''))}",
            setor="Tecnologia & IT",
        )


# --------------------------------------------------------------------------- #
# WordPress (RSS) — Alerta Emprego e Carga de Trabalhos
# --------------------------------------------------------------------------- #
class _WordPressScraper(BaseScraper):
    SITE = ""
    JOB_HREF = r"."

    def search_url(self, q: SearchQuery) -> str:
        return f"{self.SITE}?s={self.enc(q.keyword)}"

    async def search(self, q: SearchQuery, session):
        try:
            text = await self.fetch(session, self.SITE, {"s": q.keyword, "feed": "rss2"},
                                    accept="application/rss+xml,application/xml,text/xml,*/*")
            jobs = jobs_from_feed(text, self.name)
            if jobs:
                return jobs
        except Exception:  # noqa: BLE001 - tenta HTML
            pass
        html = await self.fetch(session, self.SITE, {"s": q.keyword})
        return extract_cards(html, self.SITE, self.JOB_HREF, self.name, title_selector="h2, h3, .entry-title")


class AlertaEmpregoScraper(_WordPressScraper):
    key = "alerta_emprego"
    name = "Alerta Emprego"
    homepage = SITE = "https://www.alertaemprego.pt/"
    color = "#E4572E"
    JOB_HREF = r"alertaemprego\.pt/(?!category|tag|page|author|\?)[\w-]{12,}/?$"


class CargaDeTrabalhosScraper(_WordPressScraper):
    key = "carga_trabalhos"
    name = "Carga de Trabalhos"
    homepage = SITE = "https://www.cargadetrabalhos.net/"
    color = "#7A4EAB"
    JOB_HREF = r"cargadetrabalhos\.net/\d{4}/\d{2}/\d{2}/[\w-]+|cargadetrabalhos\.net/(?!category|tag|page)[\w-]{15,}/?$"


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
