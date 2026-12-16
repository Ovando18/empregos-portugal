"""Dados de EXEMPLO para demonstrar a interface quando não há rede.

Não são vagas reais: as empresas são fictícias e os links apontam para as
páginas de pesquisa dos portais. A interface marca-os claramente.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from data.portugal_geo import load_admin

from .base import JobPosting, SearchQuery

_TITULOS = [
    ("Engenheiro Civil (m/f) — Direção de Obra", "Tempo inteiro, contrato sem termo"),
    ("Técnico BIM / Modelador Revit", "Híbrido, full-time"),
    ("Gestor de Projetos de Construção", "Presencial, efetivo"),
    ("Professor de Matemática — Ensino Secundário", "Contrato a termo certo"),
    ("Assistente Administrativo(a)", "Part-time, presencial"),
    ("Programador Python / Django", "Teletrabalho, recibos verdes"),
    ("Enfermeiro(a) — Cuidados Continuados", "Tempo inteiro"),
    ("Comercial B2B — Material de Construção", "Presencial, viatura"),
    ("Técnico de Manutenção Industrial", "Turnos, sem termo"),
    ("Rececionista de Hotel", "Termo certo, época alta"),
    ("Motorista de Pesados (CE)", "Tempo inteiro"),
    ("Técnico Superior — Câmara Municipal", "Procedimento concursal, termo incerto"),
    ("Estágio Profissional IEFP — Engenharia Civil", "Estágio ATIVAR.PT"),
    ("Analista Financeiro Júnior", "Híbrido"),
    ("Data Engineer (Azure)", "Remote, full-time"),
]
_EMPRESAS = ["Exemplo Construções SA", "Demo Engenharia Lda", "Empresa Fictícia Tech",
             "Colégio Exemplo", "Hospital Demonstração", "Município de Exemplo", "Hotel Amostra"]
_PORTAIS = ["Net-Empregos", "SAPO Emprego", "ITJobs", "Indeed", "LinkedIn", "Expresso Emprego",
            "BEP", "IEFP", "Alerta Emprego", "Landing.jobs", "Carga de Trabalhos"]


def demo_jobs(q: SearchQuery, scrapers: dict, n: int = 90) -> list[JobPosting]:
    rng = random.Random(42)
    admin = load_admin()
    now = datetime.now()
    jobs = []
    for i in range(n):
        titulo, extra = rng.choice(_TITULOS)
        d = rng.choice(list(admin))
        c = rng.choice(list(admin[d]))
        f = rng.choice(admin[d][c]) if rng.random() < 0.4 else ""
        portal = rng.choice(_PORTAIS)
        scr = next((s for s in scrapers.values() if s.name == portal), None)
        sal = rng.choice([None, None, 950, 1100, 1300, 1600, 2000, 2500, 3200])
        jobs.append(JobPosting(
            titulo=f"[EXEMPLO] {titulo}",
            url=scr.search_url(q) if scr else "https://www.net-empregos.com/",
            portal=portal,
            empresa=rng.choice(_EMPRESAS),
            localizacao=f"{c}, {d}",
            distrito=d, concelho=c, freguesia=f,
            salario_min=sal, salario_max=(sal + rng.choice([0, 200, 400])) if sal else None,
            salario_texto=f"{sal} €" if sal else "",
            data_publicacao=now - timedelta(hours=rng.randint(1, 24 * 40)),
            descricao=f"{extra}. Vaga de demonstração gerada localmente.",
        ).finalize())
    # alguns duplicados entre portais, para demonstrar a deduplicação
    for j in jobs[:8]:
        dup = JobPosting(**{**j.__dict__, "portal": "Net-Empregos" if j.portal != "Net-Empregos" else "SAPO Emprego"})
        jobs.append(dup)
    return jobs
