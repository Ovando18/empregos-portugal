# 🇵🇹 EmpregoRadar Portugal

**Monitoramento Unificado de Oportunidades Profissionais em Portugal** — agregador e painel analítico
(Streamlit) que pesquisa, normaliza, deduplica e apresenta vagas de emprego de 11 portais portugueses.

Estado verificado ao vivo em dezembro de 2026 (pesquisa "engenheiro"):

| Portal | Método de coleta | Estado verificado |
|---|---|---|
| Net-Empregos | HTML (`div.job-item`) + cookie `nechk=1` | 🟢 ~54 vagas/pesquisa (3 páginas) |
| SAPO Emprego | JSON embutido no componente Vue (`:offers='[…]'`) | 🟢 empresa, distrito, concelho, horário, remoto |
| Indeed Portugal | cloudscraper → JSON `mosaic` / HTML | 🔴 Cloudflare devolve 403 → link direto |
| LinkedIn Jobs | endpoint público *guest*, 10 vagas por pedido | 🟢 até 60 vagas; 🔴 HTTP 429 se houver muitos pedidos seguidos |
| Expresso Emprego | HTML `/emprego/pesquisa/<termo>` (`div.resultadosBox`) | 🟢 |
| BEP | postback ASP.NET reproduzido (pesquisa → 50/página → paginação) | 🟢 todas as ofertas abertas (sem data de publicação; link abre a pesquisa oficial com o código da oferta) |
| IEFP Online | HTML | 🔴 desafio anti-bot F5 (JavaScript) → requer Playwright ou link direto |
| ITJobs | API oficial (`api.itjobs.pt`, com chave) ou HTML (`div.block`) | 🟢 |
| Alerta Emprego | HTML `/ver-ofertas-empregos?q=` (`li.job-listing`) | 🟢 (o portal não mostra data de publicação) |
| Landing.jobs | API pública JSON `/api/v1/jobs` | 🟢 (tecnologia; inclui ofertas antigas, filtradas pela data) |
| Carga de Trabalhos | feed XML do WP Job Manager em `cargadetrabalhos.pt` | 🟢 (comunicação/design/marketing) |

Extras no **Radar de Busca Direta**: Google Jobs, Glassdoor PT e EURES.

## ✨ Funcionalidades

- **Filtros completos na barra lateral**: palavra-chave (frase exata / todos os termos / qualquer termo),
  área profissional (12 setores), **Distrito → Concelho → Freguesia em cascata** (20 distritos/RA,
  308 concelhos, 3 092 freguesias), regime (presencial/híbrido/teletrabalho), tipo de contrato,
  salário mínimo (870 € SMN → 6 000 €+) com opção de incluir vagas sem salário, data de publicação e
  seleção de portais.
- **KPIs**: total de vagas, vagas com salário, média salarial, portal com mais vagas, vagas das últimas 24 h.
- **4 abas**: cards executivos paginados (ordenar por recência, salário ou relevância), tabela interativa com
  `LinkColumn` + exportação **Excel formatado** e **CSV**, gráficos Plotly (distrito, portal, regime, setor,
  distribuição salarial, top concelhos) e Radar de links diretos.
- **Deduplicação inteligente**: título + empresa + concelho normalizados; a vaga mais completa é mantida e
  marcada "Publicada em N portais" (campos em falta são completados com os duplicados).
- **Resiliência**: cada portal corre isolado e em paralelo (`asyncio` + `aiohttp`); cadeia de fallback
  **aiohttp → cloudscraper → Playwright (opcional)** com rotação de *User-Agent*; deteção de anti-bot/captcha;
  o estado de cada fonte (🟢/🟡/🔴, método, tempo, erro) aparece no cabeçalho e num painel próprio.
- **Cache** `@st.cache_data(ttl=1800)` só da parte de rede: mudar salário, setor, freguesia, etc. é instantâneo.
- **Modo demonstração** com vagas fictícias claramente marcadas `[EXEMPLO]`, para explorar o painel sem rede.

## 🗂️ Estrutura

```text
empregoradar-portugal/
├── app.py                     # Interface Streamlit
├── requirements.txt / packages.txt
├── .streamlit/config.toml     # Tema (verde institucional, fundo #F7F8FA)
├── .streamlit/secrets.toml.example
├── assets/style.css           # Estilo executivo
├── data/portugal_geo.py       # Cascata Distrito → Concelho → Freguesia + resolve_location()
├── data/portugal_admin.json   # Base CAOP 2021 (offline)
├── scrapers/
│   ├── __init__.py            # Registo + orquestração assíncrona (collect / process)
│   ├── base.py                # Modelo, normalizadores (salário/data/regime/contrato/setor), HTTP, dedup, filtros
│   ├── net_empregos.py, sapo_emprego.py, itjobs.py, bep_gov.py, expresso_emprego.py,
│   ├── indeed_pt.py, iefp.py
│   ├── agregadores.py         # LinkedIn, Landing.jobs, Alerta Emprego, Carga de Trabalhos, links extra
│   └── demo.py                # Dados de exemplo (modo demonstração)
├── utils/export.py            # Excel (.xlsx) estilizado + CSV (UTF-8 com ;)
└── tests/test_core.py         # Testes offline (pytest)
```

## 🚀 Executar localmente

```bash
git clone https://github.com/<o-seu-utilizador>/empregoradar-portugal.git
cd empregoradar-portugal
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Testes: `pip install pytest && pytest -q`

## ☁️ Deploy no Streamlit Community Cloud

1. Faça *push* do repositório para o GitHub (público ou privado).
2. Em <https://share.streamlit.io> → **Create app** → escolha o repositório, branch `main` e ficheiro `app.py`.
3. (Opcional) Em **Advanced settings → Secrets**, cole `ITJOBS_API_KEY = "…"` (ver `secrets.toml.example`).
4. **Deploy**. A versão de Python recomendada é 3.11–3.13.

### Ativar o Playwright (opcional)

Para portais que só renderizam com JavaScript: descomente `playwright` em `requirements.txt`, preencha
`packages.txt` com as bibliotecas do Chromium (`libnss3 libatk1.0-0 libatk-bridge2.0-0 libcups2 libxkbcommon0
libxcomposite1 libxdamage1 libxrandr2 libgbm1 libpango-1.0-0 libasound2`, uma por linha), instale o browser
(`playwright install chromium` — no Cloud, num `st.cache_resource` que corra `subprocess.run([...])` no arranque)
e defina a variável `ENABLE_PLAYWRIGHT=1` nos *Secrets*. Aumenta bastante o tempo de arranque.

## ⚠️ Limitações honestas

- **Os portais mudam de layout e protegem-se contra bots.** Os coletores usam primeiro APIs/RSS e depois um
  parser heurístico (procura links de anúncio pelo padrão do URL e extrai o "card" à volta), menos frágil do
  que seletores CSS fixos — mas pode ser preciso ajustar o `JOB_HREF`/URL de pesquisa de um portal. Cada
  coletor tem estas constantes no topo do ficheiro.
- **LinkedIn e Indeed** bloqueiam com frequência IPs de datacenter (como o Streamlit Cloud). O painel mostra o
  estado 🔴 e o **Radar de Busca Direta** / botão **"Gerar Links de Busca Direta nos Portais"** abre a pesquisa
  com os mesmos filtros no browser do utilizador.
- **IEFP** está protegido por um desafio JavaScript F5; sem Playwright, só funciona o link direto.
- **Salário**: a maioria dos anúncios portugueses não publica salário nas listagens, por isso
  "Com salário divulgado" é frequentemente baixo; o padrão "Incluir vagas sem salário" está ativo.
- Salários anuais são convertidos para mensal ÷ 14 (regime português); por hora × 168; por dia × 21.
- "Presencial" inclui vagas sem regime indicado (a maioria dos anúncios presenciais não o diz).
- Respeite os Termos de Utilização de cada portal; use a ferramenta para pesquisa pessoal, com moderação
  (a cache de 30 min evita pedidos repetidos).

## 🗺️ Dados geográficos

`data/portugal_admin.json` deriva da **CAOP 2021 (DGT)**, via dataset
[Divisões Administrativas de Portugal](https://github.com/evaristopae/dataset-divisoes-admin-portugal)
(evaristopae, **CC BY 4.0**). Para atualizar a partir de <https://json.geoapi.pt>:

```bash
python -m data.portugal_geo --refresh
```

## Licença

MIT para o código. Dados geográficos: CC BY 4.0 (atribuição acima).
