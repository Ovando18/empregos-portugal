"""EmpregoRadar Portugal — Monitoramento Unificado de Oportunidades Profissionais em Portugal.

Executar localmente:  streamlit run app.py
"""
from __future__ import annotations

import html
import math
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from data import portugal_geo as geo
from scrapers import SCRAPERS, SearchQuery, collect_sync, extra_links, network_query, process
from scrapers.base import CONTRATOS, REGIMES, SALARIO_MINIMO_NACIONAL, SETORES, SourceStatus
from scrapers.demo import demo_jobs
from utils.export import to_csv_bytes, to_excel_bytes

ROOT = Path(__file__).parent
VERDE, BORDO, DOURADO = "#0A5C36", "#9E1B22", "#C59B27"

st.set_page_config(
    page_title="EmpregoRadar Portugal",
    page_icon="🇵🇹",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(f"<style>{(ROOT / 'assets' / 'style.css').read_text(encoding='utf-8')}</style>",
            unsafe_allow_html=True)

esc = html.escape
PORTAL_COLORS = {s.name: s.color for s in SCRAPERS.values()}
DATAS = {"Últimas 24 horas": 1, "Últimos 3 dias": 3, "Últimos 7 dias": 7,
         "Últimos 30 dias": 30, "Qualquer data": None}


# --------------------------------------------------------------------------- #
# Dados (cache 30 min)
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=1800, show_spinner=False)
def fetch_cached(cache_key: str, _q: SearchQuery):
    """Coleta bruta nos portais. ``cache_key`` identifica a pesquisa de rede."""
    return collect_sync(_q)


@st.cache_data(show_spinner=False)
def geo_lists():
    return geo.distritos(), geo.stats()


# --------------------------------------------------------------------------- #
# Barra lateral — filtros
# --------------------------------------------------------------------------- #
def _prune(key: str, options: list[str]) -> None:
    """Remove da seleção valores que deixaram de existir nas opções (cascata)."""
    if key in st.session_state:
        st.session_state[key] = [v for v in st.session_state[key] if v in options]


def sidebar() -> tuple[SearchQuery, bool, bool]:
    sb = st.sidebar
    sb.markdown(f"<div style='font-weight:700;font-size:1.15rem;color:{VERDE}'>🇵🇹 EmpregoRadar</div>"
                "<div style='color:#64748B;font-size:.8rem;margin-bottom:6px'>Filtros de pesquisa</div>",
                unsafe_allow_html=True)

    sb.markdown("### Palavra-chave / Cargo")
    keyword = sb.text_input("Cargo ou palavra-chave", placeholder="ex.: Engenheiro Civil, BIM, Professor",
                            key="keyword", label_visibility="collapsed")
    modo = sb.radio("Modo de correspondência", ["Todos os termos", "Frase exata", "Qualquer termo"],
                    horizontal=False, key="modo", help="Como a palavra-chave é comparada com título/descrição.")

    sb.markdown("### Área profissional")
    setores = sb.multiselect("Setor", SETORES, key="setores", placeholder="Todos os setores")

    sb.markdown("### Localização")
    distritos, _ = geo_lists()
    sel_d = sb.multiselect("Distrito / Região Autónoma", distritos, key="distritos", placeholder="Todos")
    conc_opts = geo.concelhos(sel_d)
    _prune("concelhos", conc_opts)
    sel_c = sb.multiselect(f"Concelho ({len(conc_opts)})", conc_opts, key="concelhos", placeholder="Todos")
    freg_opts = geo.freguesias(sel_c, sel_d)
    _prune("freguesias", freg_opts)
    sel_f = sb.multiselect(f"Freguesia ({len(freg_opts)})", freg_opts, key="freguesias",
                           placeholder="Todas" if sel_c else "Escolha primeiro um concelho",
                           disabled=not sel_c)

    sb.markdown("### Regime e contrato")
    regime = sb.selectbox("Regime de trabalho", ["Todos", *REGIMES], key="regime")
    contratos = sb.multiselect("Tipo de contrato / horário", CONTRATOS, key="contratos", placeholder="Todos")
    incl_sc = sb.checkbox("Incluir vagas sem tipo de contrato indicado", value=True, key="incl_sc",
                          disabled=not contratos)

    sb.markdown("### Faixa salarial (€/mês bruto)")
    sal = sb.slider("Salário mínimo desejado", SALARIO_MINIMO_NACIONAL, 6000, SALARIO_MINIMO_NACIONAL,
                    step=50, format="%d €", key="sal",
                    help=f"{SALARIO_MINIMO_NACIONAL} € = Salário Mínimo Nacional. 6.000 € = 6.000 € ou mais.")
    incl_ss = sb.checkbox("Incluir vagas sem salário divulgado", value=True, key="incl_ss")

    sb.markdown("### Data de publicação")
    data_lbl = sb.selectbox("Publicadas em", list(DATAS), index=3, key="data")

    sb.markdown("### Portais")
    nomes = {s.name: k for k, s in SCRAPERS.items()}
    portais = sb.multiselect("Portais a consultar", list(nomes), default=list(nomes), key="portais")

    sb.markdown("<hr class='er-sep'>", unsafe_allow_html=True)
    demo = sb.toggle("Modo demonstração (dados de exemplo)", key="demo",
                     help="Mostra vagas FICTÍCIAS para explorar o painel sem acesso à rede.")
    pesquisar = sb.button("🔎  Pesquisar vagas", type="primary", width="stretch")
    links = sb.button("🔗  Gerar Links de Busca Direta nos Portais", width="stretch")

    q = SearchQuery(
        keyword=keyword.strip(), modo_keyword=modo, setores=tuple(setores),
        distritos=tuple(sel_d), concelhos=tuple(sel_c), freguesias=tuple(sel_f),
        regime=regime, contratos=tuple(contratos), salario_min=int(sal),
        incluir_sem_salario=incl_ss, incluir_sem_contrato=incl_sc, dias=DATAS[data_lbl],
        portais=tuple(nomes[p] for p in portais),
    )
    return q, pesquisar, links


# --------------------------------------------------------------------------- #
# Componentes visuais
# --------------------------------------------------------------------------- #
def header(statuses: list[SourceStatus] | None) -> None:
    chips = ""
    if statuses:
        chips = "".join(
            f"<span class='er-chip' title='{esc(s.mensagem)}'><span class='dot dot-{s.estado}'></span>"
            f"{esc(s.portal)} · {s.vagas}</span>" for s in statuses)
    else:
        chips = f"<span class='er-chip'><span class='dot dot-desativado'></span>{len(SCRAPERS)} portais prontos · aguardando pesquisa</span>"
    st.markdown(
        f"""<div class="er-header">
              <h1>EmpregoRadar Portugal</h1>
              <div class="er-sub">Monitoramento Unificado de Oportunidades Profissionais em Portugal</div>
              <div class="er-status">{chips}</div>
            </div>""",
        unsafe_allow_html=True,
    )


def fmt_eur(v: float | None) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{v:,.0f} €".replace(",", ".")


def kpis(df: pd.DataFrame) -> None:
    total = len(df)
    com_sal = int(df["salario_min"].notna().sum()) if total else 0
    media = df["salario_min"].mean() if com_sal else None
    portal_top, portal_n = "—", 0
    if total:
        vc = df["portais"].str.split(", ").explode().value_counts()
        portal_top, portal_n = vc.index[0], int(vc.iloc[0])
    ult24 = int((df["data_publicacao"] >= datetime.now() - timedelta(days=1)).sum()) if total else 0
    dup = int(df["duplicado"].sum()) if total else 0
    cards = [
        ("Total de vagas", f"{total:,}".replace(",", "."), f"{dup} em vários portais", ""),
        ("Com salário divulgado", f"{com_sal}", f"{(com_sal / total * 100 if total else 0):.0f}% do total", ""),
        ("Média salarial", fmt_eur(media), "bruto mensal (vagas com valor)", ""),
        ("Portal com mais vagas", esc(portal_top), f"{portal_n} vagas", ""),
        ("Últimas 24 horas", f"{ult24}", "novas oportunidades", "acento"),
    ]
    st.markdown("<div class='er-kpis'>" + "".join(
        f"<div class='er-kpi {c}'><div class='lbl'>{l}</div><div class='val'>{v}</div><div class='det'>{d}</div></div>"
        for l, v, d, c in cards) + "</div>", unsafe_allow_html=True)


def portal_tag(name: str) -> str:
    return f"<span class='er-tag' style='background:{PORTAL_COLORS.get(name, '#64748B')}'>{esc(name)}</span>"


def job_card(r: pd.Series) -> str:
    local = " · ".join(x for x in (r["freguesia"], r["concelho"], r["distrito"]) if x) or (r["localizacao"] or "Localização não indicada")
    if pd.notna(r["salario_min"]):
        sal = fmt_eur(r["salario_min"]) + (f" – {fmt_eur(r['salario_max'])}" if pd.notna(r["salario_max"]) and r["salario_max"] != r["salario_min"] else "")
        sal_html = f"<span class='sal'>💶 {sal}</span>"
    else:
        sal_html = "<span class='sal na'>💶 A combinar</span>"
    data = r["data_publicacao"]
    data_txt = data.strftime("%d/%m/%Y") if pd.notna(data) else "Data n/d"
    novo = pd.notna(data) and data >= datetime.now() - timedelta(days=1)
    tags = [portal_tag(p) for p in r["portais"].split(", ")]
    if novo:
        tags.insert(0, "<span class='er-tag novo'>NOVA · 24h</span>")
    if r["duplicado"]:
        tags.append(f"<span class='er-tag dupl'>Publicada em {r['n_portais']} portais</span>")
    tags.append(f"<span class='er-tag soft'>{esc(r['setor'])}</span>")
    contrato = r["contratos"] or "Contrato n/d"
    return f"""
    <div class="er-job {'dup' if r['duplicado'] else ''}">
      <div>
        <div class="t">{esc(r['titulo'])}</div>
        <div class="e">{esc(r['empresa'] or 'Empresa confidencial')}</div>
        <div class="meta">
          <span>📍 {esc(local)}</span><span>🏢 {esc(r['regime'])}</span>
          <span>📄 {esc(contrato)}</span>{sal_html}<span>🗓️ {data_txt}</span>
        </div>
        <div class="tags">{''.join(tags)}</div>
      </div>
      <div><a class="er-cta" href="{esc(r['url'], quote=True)}" target="_blank" rel="noopener noreferrer">Candidatar-se / Ver Anúncio ↗</a></div>
    </div>"""


def radar_html(q: SearchQuery, statuses: list[SourceStatus] | None) -> str:
    est = {s.portal: s for s in statuses or []}
    cards = []
    for s in SCRAPERS.values():
        st_ = est.get(s.name)
        nota = s.nota or ("Compatível com servidores cloud" if s.cloud_friendly else "Pode bloquear servidores cloud")
        estado = f"{st_.emoji} {esc(st_.mensagem)}" if st_ else esc(nota)
        url = s.search_url(q)
        cards.append(f"<a class='card' style='--c:{s.color}' href='{esc(url, quote=True)}' target='_blank' rel='noopener'>"
                     f"<div class='n'>{esc(s.name)} ↗</div><div class='u'>{esc(url[:110])}</div>"
                     f"<div class='s'>{estado}</div></a>")
    for nome, url, cor in extra_links(q):
        cards.append(f"<a class='card' style='--c:{cor}' href='{esc(url, quote=True)}' target='_blank' rel='noopener'>"
                     f"<div class='n'>{esc(nome)} ↗</div><div class='u'>{esc(url[:110])}</div>"
                     f"<div class='s'>Pesquisa complementar</div></a>")
    return "<div class='er-radar'>" + "".join(cards) + "</div>"


@st.dialog("🔗 Links de Busca Direta", width="large")
def links_dialog(q: SearchQuery) -> None:
    filtros = q.keyword or "(sem palavra-chave)"
    if q.location_hint:
        filtros += f" · {q.location_hint}"
    st.caption(f"Pesquisa pré-configurada: **{filtros}**. Abre os resultados diretamente em cada portal — "
               "útil para portais que bloqueiam recolha automática em servidores cloud (LinkedIn, Indeed).")
    st.markdown(radar_html(q, st.session_state.get("statuses")), unsafe_allow_html=True)


def chart_layout(fig, height: int = 360):
    fig.update_layout(
        height=height, margin=dict(l=8, r=16, t=40, b=8), plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF",
        font=dict(family="Inter, sans-serif", color="#334155", size=12), showlegend=False,
        title_font=dict(size=14, color="#1E293B"), bargap=0.35,
        hoverlabel=dict(bgcolor="#FFFFFF", font_size=12, bordercolor="#E2E8F0"),
    )
    fig.update_xaxes(gridcolor="#EEF2F6", zeroline=False, linecolor="#E2E8F0")
    fig.update_yaxes(gridcolor="#EEF2F6", zeroline=False, linecolor="#E2E8F0")
    return fig


def hbar(series: pd.Series, title: str, color: str, height: int = 360):
    d = series.sort_values().reset_index()
    d.columns = ["cat", "n"]
    fig = px.bar(d, x="n", y="cat", orientation="h", title=title, text="n",
                 labels={"n": "Vagas", "cat": ""})
    fig.update_traces(marker_color=color, marker_cornerradius=4, textposition="outside",
                      cliponaxis=False, hovertemplate="%{y}: %{x} vagas<extra></extra>")
    return chart_layout(fig, max(height, 26 * len(d) + 80))


# --------------------------------------------------------------------------- #
# Página
# --------------------------------------------------------------------------- #
q, pesquisar, gerar_links = sidebar()

if gerar_links:
    links_dialog(q)

if pesquisar or (st.session_state.get("demo") and "raw" not in st.session_state):
    if st.session_state.get("demo"):
        jobs = demo_jobs(q, SCRAPERS)
        statuses = [SourceStatus(s.name, "ok", sum(j.portal == s.name for j in jobs), "demonstração", 0.0, "demo")
                    for s in SCRAPERS.values() if s.key in q.portais]
        st.session_state["raw"] = (jobs, statuses)
        st.session_state["demo_active"] = True
    else:
        nq = network_query(q)
        with st.spinner(f"A consultar {len(q.portais)} portais em paralelo…"):
            st.session_state["raw"] = fetch_cached(nq.cache_key(), nq)
        st.session_state["demo_active"] = False
    st.session_state["searched_at"] = datetime.now()

raw = st.session_state.get("raw")
rows, statuses = process(*raw, q) if raw else ([], None)
st.session_state["statuses"] = statuses

header(statuses)

if not raw:
    d_stats = geo_lists()[1]
    st.markdown(
        f"""<div class="er-empty">
        <div style="font-size:2rem">🧭</div>
        <div style="font-size:1.1rem;font-weight:600;color:#1E293B;margin:6px 0">Defina os filtros e clique em <b>Pesquisar vagas</b></div>
        <div>{len(SCRAPERS)} portais integrados · {d_stats['distritos']} distritos/RA · {d_stats['concelhos']} concelhos ·
        {d_stats['freguesias']:,} freguesias (CAOP)</div>
        <div style="margin-top:6px;font-size:.85rem">Sem rede ou para explorar o painel, ative o <b>Modo demonstração</b> na barra lateral.</div>
        </div>""".replace(",", "."), unsafe_allow_html=True)
    st.stop()

if st.session_state.get("demo_active"):
    st.markdown("<div class='er-demo'>⚠️ <b>Modo demonstração:</b> as vagas abaixo são <b>fictícias</b> "
                "(marcadas com [EXEMPLO]) e servem apenas para explorar o painel.</div>", unsafe_allow_html=True)

df = pd.DataFrame(rows)
if not df.empty:
    df["data_publicacao"] = pd.to_datetime(df["data_publicacao"], errors="coerce")
    for c in ("salario_min", "salario_max"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
kpis(df)

with st.expander("📡 Estado dos portais consultados", expanded=False):
    st.dataframe(
        pd.DataFrame([{"": s.emoji, "Portal": s.portal, "Estado": s.estado, "Vagas (após filtros)": s.vagas,
                       "Detalhe": s.mensagem, "Método": s.metodo, "Tempo (s)": round(s.tempo_s, 1)}
                      for s in statuses or []]),
        hide_index=True, width="stretch")
    if "searched_at" in st.session_state:
        st.caption(f"Recolha às {st.session_state['searched_at']:%H:%M:%S} · resultados em cache durante 30 minutos.")

tab1, tab2, tab3, tab4 = st.tabs(["📋 Lista de Vagas", "📊 Tabela & Exportação",
                                  "🗺️ Análise Geográfica & Setorial", "🔗 Radar de Busca Direta"])

# ---- Aba 1: cards ----------------------------------------------------------- #
with tab1:
    if df.empty:
        st.markdown("<div class='er-empty'>Nenhuma vaga corresponde aos filtros. Alargue os critérios ou "
                    "use o <b>Radar de Busca Direta</b> para pesquisar nos portais.</div>", unsafe_allow_html=True)
    else:
        c1, c2, c3 = st.columns([2, 1, 1])
        ordem = c1.radio("Ordenar por", ["Mais recentes", "Maior salário", "Relevância"], horizontal=True)
        por_pag = c2.selectbox("Por página", [10, 20, 50], index=1)
        if ordem == "Mais recentes":
            view = df.sort_values("data_publicacao", ascending=False, na_position="last")
        elif ordem == "Maior salário":
            view = df.assign(_s=df[["salario_min", "salario_max"]].max(axis=1)).sort_values("_s", ascending=False, na_position="last")
        else:
            view = df.sort_values(["relevancia", "data_publicacao"], ascending=False, na_position="last")
        n_pag = max(1, math.ceil(len(view) / por_pag))
        pag = c3.number_input(f"Página (de {n_pag})", 1, n_pag, 1)
        sub = view.iloc[(pag - 1) * por_pag: pag * por_pag]
        st.markdown("".join(job_card(r) for _, r in sub.iterrows()), unsafe_allow_html=True)
        st.caption(f"A mostrar {len(sub)} de {len(view)} vagas · página {pag}/{n_pag}")

# ---- Aba 2: tabela + export ------------------------------------------------- #
with tab2:
    if df.empty:
        st.info("Sem dados para mostrar.")
    else:
        cols = ["titulo", "empresa", "distrito", "concelho", "freguesia", "regime", "contratos",
                "salario_min", "salario_max", "setor", "data_publicacao", "portais", "url"]
        st.dataframe(
            df[cols].sort_values("data_publicacao", ascending=False, na_position="last"),
            hide_index=True, width="stretch", height=520,
            column_config={
                "titulo": st.column_config.TextColumn("Título", width="large"),
                "empresa": "Empresa", "distrito": "Distrito/RA", "concelho": "Concelho", "freguesia": "Freguesia",
                "regime": "Regime", "contratos": "Contrato", "setor": "Setor", "portais": "Portal(is)",
                "salario_min": st.column_config.NumberColumn("Salário mín.", format="%d €"),
                "salario_max": st.column_config.NumberColumn("Salário máx.", format="%d €"),
                "data_publicacao": st.column_config.DateColumn("Publicação", format="DD/MM/YYYY"),
                "url": st.column_config.LinkColumn("Anúncio", display_text="Abrir ↗"),
            },
        )
        filtros_txt = {"Palavra-chave": q.keyword, "Distritos": ", ".join(q.distritos),
                       "Concelhos": ", ".join(q.concelhos), "Regime": q.regime if q.regime != "Todos" else ""}
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        d1, d2, _ = st.columns([1, 1, 3])
        d1.download_button("⬇️ Excel (.xlsx)", to_excel_bytes(df, filtros_txt), f"empregoradar_{stamp}.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
        d2.download_button("⬇️ CSV", to_csv_bytes(df), f"empregoradar_{stamp}.csv", "text/csv",
                           width="stretch")

# ---- Aba 3: análise --------------------------------------------------------- #
with tab3:
    if df.empty:
        st.info("Sem dados para analisar.")
    else:
        a, b = st.columns(2)
        with a:
            dist = df["distrito"].replace("", "Não identificado / Remoto").value_counts()
            st.plotly_chart(hbar(dist, "Vagas por Distrito / Região Autónoma", VERDE, 420), width="stretch")
        with b:
            port = df["portais"].str.split(", ").explode().value_counts()
            st.plotly_chart(hbar(port, "Vagas por Portal (inclui duplicadas)", VERDE, 420), width="stretch")
        c, d = st.columns(2)
        with c:
            reg = df["regime"].value_counts()
            st.plotly_chart(hbar(reg, "Vagas por Regime de Trabalho", VERDE, 300), width="stretch")
        with d:
            setr = df["setor"].value_counts()
            st.plotly_chart(hbar(setr, "Vagas por Área Profissional", VERDE, 300), width="stretch")
        sal = df["salario_min"].dropna()
        if len(sal):
            fig = px.histogram(sal, nbins=min(20, max(5, len(sal) // 3)), title=f"Distribuição salarial — {len(sal)} vagas com valor (€/mês bruto)",
                               labels={"value": "Salário mínimo anunciado (€)", "count": "Vagas"})
            fig.update_traces(marker_color=BORDO, marker_line_color="#FFFFFF", marker_line_width=2,
                              hovertemplate="%{x} €: %{y} vagas<extra></extra>")
            fig.add_vline(x=SALARIO_MINIMO_NACIONAL, line_dash="dot", line_color=DOURADO,
                          annotation_text="SMN", annotation_position="top")
            fig.add_vline(x=sal.median(), line_color="#334155", line_width=1,
                          annotation_text=f"Mediana {fmt_eur(sal.median())}", annotation_position="top right")
            st.plotly_chart(chart_layout(fig, 340), width="stretch")
        else:
            st.caption("Nenhuma vaga com salário divulgado para traçar a distribuição salarial.")
        top_c = df.loc[df["concelho"] != "", "concelho"].value_counts().head(15)
        if len(top_c):
            st.plotly_chart(hbar(top_c, "Top 15 Concelhos", VERDE, 300), width="stretch")

# ---- Aba 4: radar ----------------------------------------------------------- #
with tab4:
    st.markdown("Links pré-configurados com os filtros atuais (cargo + concelho/distrito, data e regime quando o "
                "portal o suporta). Funcionam mesmo quando o portal bloqueia recolha automática.")
    st.markdown(radar_html(q, statuses), unsafe_allow_html=True)

st.markdown(
    "<div class='er-footer'>EmpregoRadar Portugal · Dados recolhidos de fontes públicas; a informação de cada vaga "
    "é da responsabilidade do portal de origem. Divisão administrativa: CAOP 2021 (DGT).</div>",
    unsafe_allow_html=True)
