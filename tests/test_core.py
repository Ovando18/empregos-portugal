"""Testes offline (sem rede) dos normalizadores, parsers e deduplicação."""
import asyncio
import json
from datetime import datetime, timedelta

from data import portugal_geo as geo
from scrapers import SCRAPERS, process
from scrapers.agregadores import LandingJobsScraper, LinkedInScraper
from scrapers.base import (JobPosting, SearchQuery, apply_filters, deduplicate, extract_cards,
                           jobs_from_feed, parse_date, parse_salary)
from scrapers.indeed_pt import IndeedScraper


def test_geo_counts():
    assert geo.stats() == {"distritos": 20, "concelhos": 308, "freguesias": 3092}
    assert "Sintra" in geo.concelhos(["Lisboa"])
    assert "Sintra" not in geo.concelhos(["Porto"])
    assert geo.freguesias([]) == []
    assert geo.resolve_location("Vila Nova de Gaia, Porto")["distrito"] == "Porto"
    assert geo.resolve_location("Funchal")["distrito"] == "R.A. Madeira"


def test_salary_and_dates():
    assert parse_salary("1.200€ - 1.500€") == (1200, 1500)
    assert parse_salary("€1,250 - €1,800 per month") == (1250, 1800)
    assert parse_salary("28.000 € anuais")[0] == 2000
    assert parse_salary("2 vagas em 2024") == (None, None)
    now = datetime(2026, 12, 16, 12)
    assert parse_date("há 3 dias", now) == now - timedelta(days=3)
    assert parse_date("10-12-2026", now) == datetime(2026, 12, 10)


NET_HTML = """<html><body><div class="job-item">
 <h2><a href="/12345678/engenheiro-civil-m-f/" class="oferta-link">Engenheiro Civil (M/F)</a></h2>
 <ul><li class="date">15-12-2026</li><li class="zona">Braga</li><li class="empresa">Construtora Exemplo</li></ul>
 <p>Contrato sem termo, 1.400€</p></div>
 <div class="job-item"><h2><a href="/87654321/professor-ingles/">Professor de Inglês</a></h2>
 <ul><li class="local">Lisboa</li></ul></div>
 <a href="/sobre">Sobre</a></body></html>"""


def test_heuristic_cards():
    jobs = [j.finalize() for j in extract_cards(NET_HTML, "https://www.net-empregos.com/",
                                                SCRAPERS["net_empregos"].JOB_HREF, "Net-Empregos")]
    assert len(jobs) == 2
    j = jobs[0]
    assert j.url == "https://www.net-empregos.com/12345678/engenheiro-civil-m-f/"
    assert j.empresa == "Construtora Exemplo" and j.distrito == "Braga"
    assert j.salario_min == 1400 and "Termo Incerto / Efetivo" in j.contratos
    assert j.setor == "Engenharia & Construção"


LI_HTML = """<li><div class="base-card base-search-card job-search-card">
<a class="base-card__full-link" href="https://pt.linkedin.com/jobs/view/bim-coordinator-123?refId=x"></a>
<h3 class="base-search-card__title">BIM Coordinator</h3>
<h4 class="base-search-card__subtitle"><a>Acme Engenharia</a></h4>
<span class="job-search-card__location">Porto, Porto, Portugal</span>
<time class="job-search-card__listdate" datetime="2026-12-14">2 days ago</time></div></li>"""


def test_linkedin_parser():
    jobs = LinkedInScraper().parse(LI_HTML)
    assert len(jobs) == 1
    j = jobs[0].finalize()
    assert j.url.endswith("bim-coordinator-123") and j.empresa == "Acme Engenharia"
    assert j.concelho == "Porto" and j.data_publicacao == datetime(2026, 12, 14)


def test_indeed_mosaic():
    payload = {"metaData": {"mosaicProviderJobCardsModel": {"results": [{
        "jobkey": "abc123", "title": "Gestor de Projetos", "company": "XPTO", "formattedLocation": "Lisboa",
        "salarySnippet": {"text": "1.800 € - 2.200 € por mês"}, "pubDate": 1765800000000}]}}}
    html = f'<script>window.mosaic.providerData["mosaic-provider-jobcards"]={json.dumps(payload)};\n</script>'

    class FakeIndeed(IndeedScraper):
        async def fetch(self, *a, **k):
            return html
    jobs = asyncio.run(FakeIndeed().search(SearchQuery(keyword="gestor"), None))
    j = jobs[0].finalize()
    assert j.url == "https://pt.indeed.com/viewjob?jk=abc123" and j.salario_min == 1800


def test_landing_and_rss():
    j = LandingJobsScraper()._from_api({"title": "Backend Dev", "url": "https://landing.jobs/at/acme-labs/backend",
                                        "city": "Lisboa", "remote": True, "gross_salary_low": 42000,
                                        "gross_salary_high": 56000, "published_at": "2026-12-10T09:00:00Z"}).finalize()
    assert j.empresa == "Acme Labs" and j.regime == "Teletrabalho" and j.salario_min == 3000
    rss = """<?xml version="1.0"?><rss version="2.0"><channel><item><title>Rececionista - Faro</title>
    <link>https://www.alertaemprego.pt/rececionista-faro/</link><pubDate>Mon, 14 Dec 2026 09:30:00 +0000</pubDate>
    <description>Local: Faro. Salário 950€. Part-time.</description></item></channel></rss>"""
    jobs = [x.finalize() for x in jobs_from_feed(rss, "Alerta Emprego")]
    assert jobs[0].distrito == "Faro" and jobs[0].salario_min == 950 and "Part-Time" in jobs[0].contratos


def _job(**kw):
    base = dict(titulo="Engenheiro Civil", url="https://a/1", portal="Net-Empregos", empresa="Obra SA",
                localizacao="Braga", data_publicacao=datetime.now())
    base.update(kw)
    return JobPosting(**base).finalize()


def test_filters_and_dedup():
    jobs = [_job(), _job(url="https://b/1", portal="SAPO Emprego", salario_texto="1500€"),
            _job(titulo="Professor", url="https://c/1", localizacao="Lisboa"),
            _job(titulo="Dev remoto", url="https://d/1", localizacao="", descricao="100% remote")]
    q = SearchQuery(distritos=("Braga",))
    kept = apply_filters(jobs, q)
    assert {j.url for j in kept} == {"https://a/1", "https://b/1", "https://d/1"}
    rows = deduplicate(kept)
    dup = [r for r in rows if r["duplicado"]][0]
    assert dup["n_portais"] == 2 and dup["salario_min"] == 1500
    q2 = SearchQuery(salario_min=2000, incluir_sem_salario=False)
    assert apply_filters(jobs, q2) == []
    rows, statuses = process(jobs, [], SearchQuery(keyword="engenheiro civil", modo_keyword="Frase exata"))
    assert len(rows) == 1


def test_search_urls():
    q = SearchQuery(keyword="engenheiro civil", concelhos=("Braga",), dias=7, regime="Híbrido")
    for s in SCRAPERS.values():
        assert s.search_url(q).startswith("https://")
    assert "f_WT=3" in SCRAPERS["linkedin"].search_url(q)
    assert "chaves=engenheiro+civil" in SCRAPERS["net_empregos"].search_url(q)
