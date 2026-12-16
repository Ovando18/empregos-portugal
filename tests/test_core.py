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


# Fixtures sintéticas que reproduzem a estrutura REAL de cada portal (validada em 12/2026).
NET_HTML = """<html><body><div class="job-item media"><div class="media-body">
 <h2><a class="oferta-link" href="/12345678/engenheiro-civil-m-f/">Engenheiro Civil (M/F)</a></h2>
 <div class="row"><img alt="Construtora Exemplo" src="x.jpg"/>
 <div class="job-ad-item"><ul><li><i class="flaticon-calendar"></i> 15-12-2026</li>
 <li><i class="flaticon-pin"></i> Braga</li><li><i class="fa fa-tags"></i> Engenharia ( Civil )</li></ul></div>
 </div></div></div>
 <div class="job-item media"><h2><a class="oferta-link" href="/87654321/professor-ingles/">Professor de Ingles</a></h2>
 <div class="job-ad-item"><ul><li><i class="flaticon-pin"></i> Lisboa</li></ul></div></div>
 <a href="/sobre">Sobre</a></body></html>"""


def test_net_empregos_parser():
    jobs = [j.finalize() for j in SCRAPERS["net_empregos"].parse(NET_HTML)]
    assert len(jobs) == 2
    j = jobs[0]
    assert j.url == "https://www.net-empregos.com/12345678/engenheiro-civil-m-f/"
    assert j.empresa == "Construtora Exemplo" and j.distrito == "Braga"
    assert j.data_publicacao == datetime(2026, 12, 15)
    assert j.setor == "Engenharia & Construção"


def test_heuristic_fallback():
    html = '<div><div class="card"><a href="/oferta/99/x">Técnico de Obra</a><span class="company">ACME</span>' \
           '<span class="location">Coimbra</span><p>Salário 1.400€, sem termo</p></div></div>'
    j = extract_cards(html, "https://x.pt/", r"/oferta/\d+", "X")[0].finalize()
    assert j.empresa == "ACME" and j.distrito == "Coimbra" and j.salario_min == 1400
    assert "Termo Incerto / Efetivo" in j.contratos


SAPO_HTML = """<search-results-component :offers='[{"id":"abc","publication_date":"2026-12-13",
 "job_district":"Leiria","job_municipality":"","location":"Pombal","job_work_hours":"Full-Time",
 "offer_name":"Engenheiro Civil","job_description":"Obra &amp; projeto","company_name":"Mendes &amp; Rodrigues Lda",
 "anonymous":false,"remote_work":false,"canonical":"engenheiro-civil",
 "link":"https:\\/\\/emprego.sapo.pt\\/offers\\/engenheiro-civil?id=abc"}]'
 :total="1"></search-results-component>"""


def test_sapo_parser():
    j = SCRAPERS["sapo_emprego"].parse(SAPO_HTML)[0].finalize()
    assert j.empresa == "Mendes & Rodrigues Lda" and j.concelho == "Pombal" and j.distrito == "Leiria"
    assert j.url == "https://emprego.sapo.pt/offers/engenheiro-civil?id=abc"
    assert "Tempo Inteiro" in j.contratos


ITJOBS_HTML = """<div class="block borderless"><div class="heading"><div class="date-box">
 <div class="d-d">29</div><div class="d-m">nov</div></div></div><ul class="list-unstyled listing">
 <li class="first"><div class="list-title"><a class="title" href="/oferta/519701/eng-cloud" title="Engenheiro Cloud">Engenheiro Cloud</a></div>
 <div class="list-name"><a href="/empresa/y">YellowIpe</a></div>
 <div class="list-details"><i class="fa fa-map-marker"></i> Porto <i class="far"></i> Híbrido</div></li></ul></div>"""


def test_itjobs_parser():
    j = SCRAPERS["itjobs"].parse(ITJOBS_HTML)[0].finalize()
    assert j.empresa == "YellowIpe" and j.distrito == "Porto" and j.regime == "Híbrido"
    assert j.data_publicacao.month == 11 and j.data_publicacao.day == 29


EXPRESSO_HTML = """<div class="posRelative resultadosBox"><div onclick="">
 <h3><a href="/emprego/diretor-de-obra/braga--portugal/2490643" title="DIRETOR DE OBRA">Diretor de Obra</a></h3>
 <h4>Grupo Exemplo</h4><span>16.12.2026 <span>|</span></span><span>|</span>Braga, Portugal<span>|</span>
 <span>Referência:</span> 2490643<div>Descrição da vaga</div></div></div>"""


def test_expresso_parser():
    j = SCRAPERS["expresso_emprego"].parse(EXPRESSO_HTML)[0].finalize()
    assert j.titulo == "Diretor de Obra" and j.empresa == "Grupo Exemplo"
    assert j.distrito == "Braga" and j.data_publicacao == datetime(2026, 12, 16)


BEP_HTML = """<table class="tableGV"><tbody><tr><td><a id="x_GvOfertaGestao_ctl02_btnDetalhes" href="#">OE202612/0499</a></td>
 <td>Procedimento Concursal Comum</td><td>CTFP por tempo indeterminado</td><td>Técnico Superior</td>
 <td>Técnico Superior</td><td>Porto</td><td><a href="#">Universidade do Porto</a></td><td>Licenciatura</td>
 <td>2026-12-28</td></tr></tbody></table>"""


def test_bep_parser():
    j = SCRAPERS["bep"].parse(BEP_HTML)[0].finalize()
    assert j.empresa == "Universidade do Porto" and j.distrito == "Porto" and j.setor == "Setor Público"
    assert j.url.endswith("#OE202612/0499")


ALERTA_HTML = """<ul><li class="job-listing"><div class="job-content"><a class="job-title" href="/ofertas/eng-civil-1347615?q=x">
 <h4>Engenheiro Civil LSF</h4></a><div class="job-meta"><span class="job-company"><a>Aristophin Lda</a></span> ·
 <span class="job-region">Leiria</span> · Expira em 6 dias</div><div class="job-short">CYPE</div></div></li></ul>"""

CARGA_XML = """<rss><channel><job-list-item><title>Designer &#038; Motion</title>
 <link>https://cargadetrabalhos.pt/ofertas/designer-motion/</link><pubDate> 16 Dec 2026 15:08:00 +0000</pubDate>
 <company><![CDATA[Meios &amp; Publicidade]]></company><job_type><![CDATA[Freelancer]></job_type>
 <job_address><![CDATA[Porto]></job_address><description><![CDATA[Recibos verdes]]></description></job-list-item></channel></rss>"""


def test_alerta_and_carga():
    a = SCRAPERS["alerta_emprego"].parse(ALERTA_HTML)[0].finalize()
    assert a.url == "https://www.alertaemprego.pt/ofertas/eng-civil-1347615" and a.empresa == "Aristophin Lda"
    assert a.distrito == "Leiria"
    c = SCRAPERS["carga_trabalhos"].parse(CARGA_XML)[0].finalize()
    assert c.titulo == "Designer & Motion" and c.empresa == "Meios & Publicidade" and c.distrito == "Porto"
    assert c.data_publicacao == datetime(2026, 12, 16, 15, 8) and "Prestação de Serviços" in c.contratos


def test_block_detection():
    from scrapers.base import BaseScraper
    assert BaseScraper._looks_blocked(200, '<script>window["bobcmn"]="1"</script>' + "x" * 50000)
    assert BaseScraper._looks_blocked(403, "")
    assert not BaseScraper._looks_blocked(200, "<div class='captcha-search-form'></div>" + "x" * 50000)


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
    # repetição no mesmo portal: funde, mas não é "multi-portal"
    same = deduplicate([_job(), _job(url="https://a/2")])
    assert len(same) == 1 and not same[0]["duplicado"]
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
