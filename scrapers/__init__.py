"""Registo de coletores e orquestração assíncrona da pesquisa multi-portal."""
from __future__ import annotations

import asyncio
import os
from typing import Any

from .agregadores import (AlertaEmpregoScraper, CargaDeTrabalhosScraper, LandingJobsScraper,
                          LinkedInScraper, extra_links)
from .base import (BaseScraper, JobPosting, SearchQuery, SourceStatus, apply_filters,
                   deduplicate, relevance)
from .bep_gov import BEPScraper
from .expresso_emprego import ExpressoEmpregoScraper
from .iefp import IEFPScraper
from .indeed_pt import IndeedScraper
from .itjobs import ITJobsScraper
from .net_empregos import NetEmpregosScraper
from .sapo_emprego import SapoEmpregoScraper

SCRAPERS: dict[str, BaseScraper] = {
    s.key: s for s in (
        NetEmpregosScraper(), SapoEmpregoScraper(), IndeedScraper(), LinkedInScraper(),
        ExpressoEmpregoScraper(), BEPScraper(), IEFPScraper(), ITJobsScraper(),
        AlertaEmpregoScraper(), LandingJobsScraper(), CargaDeTrabalhosScraper(),
    )
}

__all__ = ["SCRAPERS", "SearchQuery", "SourceStatus", "JobPosting", "collect", "collect_sync",
           "process", "network_query", "run_search", "extra_links"]


def network_query(q: SearchQuery) -> SearchQuery:
    """Só os campos que os portais recebem (o resto é filtrado localmente).
    Permite reutilizar a cache ao mexer em salário, setor, freguesia, etc."""
    return SearchQuery(keyword=q.keyword, distritos=q.distritos if len(q.distritos) == 1 else (),
                       concelhos=q.concelhos if len(q.concelhos) == 1 else (), regime=q.regime,
                       contratos=q.contratos, dias=q.dias, portais=q.portais,
                       max_por_portal=q.max_por_portal)


async def collect(q: SearchQuery) -> tuple[list[JobPosting], list[SourceStatus]]:
    """Consulta em paralelo os portais selecionados (sem filtrar)."""
    import aiohttp

    keys = [k for k in (q.portais or tuple(SCRAPERS)) if k in SCRAPERS]
    connector = aiohttp.TCPConnector(limit=12, ssl=_ssl_context())
    async with aiohttp.ClientSession(connector=connector, trust_env=True) as session:
        results = await asyncio.gather(*(SCRAPERS[k].run(q, session) for k in keys))
    jobs = [j for js, _ in results for j in js]
    return jobs, [st for _, st in results]


def process(jobs: list[JobPosting], statuses: list[SourceStatus], q: SearchQuery
            ) -> tuple[list[dict[str, Any]], list[SourceStatus]]:
    """Filtra localmente, deduplica e calcula relevância."""
    kept = apply_filters(jobs, q)
    per_portal: dict[str, int] = {}
    for j in kept:
        per_portal[j.portal] = per_portal.get(j.portal, 0) + 1
    out_status = []
    for s in statuses:
        s = SourceStatus(**s.__dict__)
        if s.estado == "ok":
            s.mensagem = f"{s.vagas} recolhidas · {per_portal.get(s.portal, 0)} após filtros"
        s.vagas = per_portal.get(s.portal, 0)
        out_status.append(s)
    rows = deduplicate(kept)
    for r in rows:
        r["relevancia"] = relevance(JobPosting(titulo=r["titulo"], url=r["url"], portal=r["portal"],
                                               descricao=r["descricao"], salario_min=r["salario_min"],
                                               data_publicacao=r["data_publicacao"]), q.keyword)
    return rows, out_status


async def run_search(q: SearchQuery) -> tuple[list[dict[str, Any]], list[SourceStatus]]:
    jobs, statuses = await collect(q)
    return process(jobs, statuses, q)


def _ssl_context():
    """Respeita SSL_CERT_FILE/REQUESTS_CA_BUNDLE (proxies corporativos)."""
    import ssl

    cafile = os.getenv("SSL_CERT_FILE") or os.getenv("REQUESTS_CA_BUNDLE")
    if cafile and os.path.exists(cafile):
        return ssl.create_default_context(cafile=cafile)
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def collect_sync(q: SearchQuery) -> tuple[list[JobPosting], list[SourceStatus]]:
    """Wrapper síncrono (Streamlit corre o script numa thread sem event loop)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(collect(q))
    finally:
        loop.close()
