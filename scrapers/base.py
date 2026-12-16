"""Núcleo dos coletores: modelo de dados, normalizadores, HTTP resiliente e deduplicação.

Estratégia de rede (por ordem, parando no primeiro sucesso):
    1. aiohttp (assíncrono, rápido, sem dependências de sistema)
    2. cloudscraper (resolve desafios JS simples da Cloudflare) — numa thread
    3. Playwright/Chromium headless — só se instalado e ``ENABLE_PLAYWRIGHT=1``

Nenhum erro de um portal é propagado: cada coletor devolve um ``SourceStatus``
que a interface mostra individualmente.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import random
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from data.portugal_geo import resolve_location, strip_accents

# --------------------------------------------------------------------------- #
# Constantes de domínio
# --------------------------------------------------------------------------- #
SALARIO_MINIMO_NACIONAL = 870  # € / mês (2025)

SETORES = [
    "Engenharia & Construção",
    "Tecnologia & IT",
    "Educação & Formação",
    "Saúde",
    "Administração & Secretariado",
    "Gestão & Finanças",
    "Comercial & Vendas",
    "Indústria & Manutenção",
    "Hotelaria & Turismo",
    "Logística & Transportes",
    "Setor Público",
    "Outros",
]

REGIMES = ["Presencial", "Híbrido", "Teletrabalho"]
NAO_INDICADO = "Não indicado"

CONTRATOS = [
    "Tempo Inteiro",
    "Part-Time",
    "Termo Certo",
    "Termo Incerto / Efetivo",
    "Prestação de Serviços",
    "Estágio Profissional",
]

# Palavras-chave (sem acentos, minúsculas) para classificação de setor.
_SETOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Tecnologia & IT": (
        "developer", "programador", "software", "devops", "frontend", "front-end", "backend",
        "back-end", "full stack", "fullstack", "data engineer", "data scientist", "sysadmin",
        "cloud", "java", "python", ".net", "react", "angular", "sap ", "qa ", "tester",
        "cyber", "ciberseguranca", "informatic", "it support", "helpdesk", "service desk",
        "analista de sistemas", "ux", "ui designer", "machine learning", "outsystems",
    ),
    "Engenharia & Construção": (
        "engenheiro civil", "engenharia civil", "construcao", "obra", "bim", "arquitet",
        "topograf", "encarregado", "pedreiro", "carpinteiro", "eletricista", "canaliz",
        "projetista", "medidor orcamentista", "fiscalizacao", "estruturas", "autocad",
        "revit", "diretor de obra", "engenheiro",
    ),
    "Educação & Formação": (
        "professor", "docente", "formador", "educador", "explicador", "ensino", "escola",
        "tutor", "auxiliar de educacao", "monitor",
    ),
    "Saúde": (
        "enfermeir", "medic", "farmac", "fisioterap", "saude", "clinic", "hospital",
        "dentist", "auxiliar de acao medica", "cuidador", "psicolog", "nutricion", "terapeuta",
    ),
    "Administração & Secretariado": (
        "administrativ", "secretari", "rececionista", "recepcionista", "assistente administrativ",
        "back office", "backoffice", "office manager", "arquivo", "front office",
    ),
    "Gestão & Finanças": (
        "contabil", "financ", "controller", "auditor", "tesouraria", "gestor de projet",
        "project manager", "recursos humanos", "rh ", "payroll", "fiscal", "banca", "economista",
        "analista financeiro", "gestor",
    ),
    "Comercial & Vendas": (
        "comercial", "vendas", "vendedor", "sales", "account manager", "key account",
        "consultor imobiliario", "marketing", "retalho", "loja", "operador de caixa",
        "call center", "contact center", "apoio ao cliente", "customer",
    ),
    "Indústria & Manutenção": (
        "operador", "manutencao", "industria", "fabril", "producao", "serralheiro",
        "soldador", "torneiro", "mecanic", "cnc", "qualidade", "eletromecanic", "tecnico de manutencao",
    ),
    "Hotelaria & Turismo": (
        "cozinheiro", "chef", "empregado de mesa", "empregada de mesa", "bar", "hotel",
        "turismo", "rececao hotel", "housekeeping", "copa", "pasteleiro", "restaura", "barista",
    ),
    "Logística & Transportes": (
        "motorista", "logistic", "armazem", "transport", "estafeta", "empilhador",
        "supply chain", "expedicao", "distribuicao", "camiao", "aprovisionamento",
    ),
    "Setor Público": (
        "camara municipal", "municipio", "junta de freguesia", "ministerio", "instituto publico",
        "administracao publica", "tecnico superior", "assistente operacional", "assistente tecnico",
        "concurso", "procedimento concursal", "mobilidade", "bep", "direcao-geral",
    ),
}

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
]

# Marcadores inequívocos de páginas de desafio (verificados em qualquer resposta)
_STRONG_BLOCK_MARKERS = (
    "cf-challenge", "challenge-platform", "just a moment...", "ddos-guard",
    "request unsuccessful. incapsula", 'window["bobcmn"]', "/tspd/",  # F5 BIG-IP ASM
)
# Marcadores ambíguos (só em respostas pequenas, típicas de páginas de bloqueio)
_BLOCK_MARKERS = (
    "captcha", "are you a robot", "access denied", "verify you are human",
    "attention required", "unusual traffic",
)


# --------------------------------------------------------------------------- #
# Modelos
# --------------------------------------------------------------------------- #
@dataclass
class SearchQuery:
    """Parâmetros de pesquisa (hashable via ``cache_key`` para o st.cache_data)."""

    keyword: str = ""
    modo_keyword: str = "Todos os termos"  # "Frase exata" | "Todos os termos" | "Qualquer termo"
    setores: tuple[str, ...] = ()
    distritos: tuple[str, ...] = ()
    concelhos: tuple[str, ...] = ()
    freguesias: tuple[str, ...] = ()
    regime: str = "Todos"
    contratos: tuple[str, ...] = ()
    salario_min: int = SALARIO_MINIMO_NACIONAL
    incluir_sem_salario: bool = True
    incluir_sem_contrato: bool = True
    dias: int | None = 30  # None = qualquer data
    portais: tuple[str, ...] = ()
    max_por_portal: int = 60

    @property
    def location_hint(self) -> str:
        """Melhor texto de localização para enviar aos portais (concelho > distrito)."""
        if len(self.concelhos) == 1:
            return self.concelhos[0]
        if len(self.distritos) == 1:
            return self.distritos[0].replace("R.A. ", "")
        return ""

    def cache_key(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)


@dataclass
class JobPosting:
    titulo: str
    url: str
    portal: str
    empresa: str = ""
    localizacao: str = ""
    distrito: str = ""
    concelho: str = ""
    freguesia: str = ""
    regime: str = NAO_INDICADO
    contratos: list[str] = field(default_factory=list)
    salario_min: float | None = None
    salario_max: float | None = None
    salario_texto: str = ""
    data_publicacao: datetime | None = None
    descricao: str = ""
    setor: str = "Outros"

    def finalize(self) -> "JobPosting":
        """Preenche campos derivados a partir do texto disponível."""
        self.titulo = clean_text(self.titulo)[:200]
        self.empresa = clean_text(self.empresa)[:120]
        self.localizacao = clean_text(self.localizacao)[:150]
        self.descricao = clean_text(self.descricao)[:800]
        blob = " ".join([self.titulo, self.localizacao, self.descricao, self.salario_texto,
                         " ".join(self.contratos), self.regime])
        if not self.distrito:
            geo = resolve_location(self.localizacao) if self.localizacao else {}
            if not geo.get("distrito"):
                geo = resolve_location(self.titulo) or {}
            self.distrito = geo.get("distrito", "")
            self.concelho = self.concelho or geo.get("concelho", "")
            self.freguesia = self.freguesia or geo.get("freguesia", "")
        if self.regime == NAO_INDICADO:
            self.regime = detect_regime(blob)
        self.contratos = sorted(set(self.contratos) | set(detect_contracts(blob)), key=CONTRATOS.index)
        if self.salario_min is None and self.salario_texto:
            self.salario_min, self.salario_max = parse_salary(self.salario_texto)
        if self.salario_min is None:
            smin, smax = parse_salary(self.descricao)
            if smin:
                self.salario_min, self.salario_max = smin, smax
        if self.setor == "Outros":
            self.setor = classify_sector(f"{self.titulo} {self.empresa} {self.descricao}", self.portal)
        return self

    def to_row(self) -> dict[str, Any]:
        row = asdict(self)
        row["contratos"] = ", ".join(self.contratos)
        return row


@dataclass
class SourceStatus:
    portal: str
    estado: str  # "ok" | "vazio" | "bloqueado" | "erro" | "desativado" | "links"
    vagas: int = 0
    mensagem: str = ""
    tempo_s: float = 0.0
    metodo: str = ""

    @property
    def emoji(self) -> str:
        return {"ok": "🟢", "vazio": "🟡", "bloqueado": "🔴", "erro": "🔴",
                "desativado": "⚪", "links": "🔗"}.get(self.estado, "⚪")


class BlockedError(RuntimeError):
    """O portal respondeu com anti-bot / captcha / 403."""


# --------------------------------------------------------------------------- #
# Normalizadores
# --------------------------------------------------------------------------- #
_WS = re.compile(r"\s+")


def clean_text(text: Any) -> str:
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    if "<" in text and ">" in text:
        text = BeautifulSoup(text, "lxml").get_text(" ")
    if "&" in text:
        text = html.unescape(html.unescape(text))
    return _WS.sub(" ", text).strip()


def _to_number(raw: str) -> float | None:
    """'1.200,50' -> 1200.5 ; '1,200' -> 1200 ; '30k' -> 30000."""
    s = raw.strip().lower().replace(" ", "").replace("\u00a0", "")
    mult = 1000 if s.endswith("k") else 1
    s = s.rstrip("k")
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = s.replace(",", "") if len(tail) == 3 else f"{head.replace(',', '')}.{tail}"
    elif "." in s:
        head, _, tail = s.rpartition(".")
        if len(tail) == 3:
            s = s.replace(".", "")
    try:
        return float(s) * mult
    except ValueError:
        return None


_SAL_NUM = r"(\d{1,3}(?:[.,\s\u00a0]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?\s?k?)"
_SAL_RE = re.compile(
    rf"(?:€|eur|euros?)?\s*{_SAL_NUM}\s*(?:€|eur|euros?)?"
    rf"(?:\s*(?:-|–|a|até|to)\s*(?:€|eur)?\s*{_SAL_NUM}\s*(?:€|eur|euros?)?)?",
    re.I,
)


def parse_salary(text: str | None) -> tuple[float | None, float | None]:
    """Extrai salário bruto mensal (€) de textos como '1.200€ - 1.500€', '€30k-40k/ano',
    '12 €/hora', '25.000 € anuais'. Valores anuais são divididos por 14 (regime português)."""
    if not text:
        return None, None
    t = strip_accents(text)
    if not re.search(r"€|eur|salario|remuneracao|vencimento|ordenado|/mes|/ano|k\b", t):
        return None, None
    best: tuple[float | None, float | None] = (None, None)
    for m in _SAL_RE.finditer(t):
        a, b = _to_number(m.group(1) or ""), _to_number(m.group(2) or "") if m.group(2) else None
        if a is None:
            continue
        window = t[m.start(): m.end() + 25]
        ctx_before = t[max(0, m.start() - 40): m.start()]
        has_cur = "€" in window or "eur" in window or "€" in ctx_before[-6:]
        if not has_cur and not re.search(r"salario|remuneracao|vencimento|ordenado", ctx_before):
            continue
        factor = 1.0
        if re.search(r"/\s*h|hora|hour", window):
            factor = 168
        elif re.search(r"/\s*dia|diari|per day", window):
            factor = 21
        elif re.search(r"/\s*ano|anua|year|annual|brutos? anuais", window) or a >= 12000:
            factor = 1 / 14
        lo = a * factor
        hi = (b * factor) if b else None
        if hi and hi < lo:
            lo, hi = hi, lo
        if 300 <= lo <= 40000:
            best = (round(lo, 0), round(hi, 0) if hi and hi <= 60000 else None)
            break
    return best


_MESES = {
    "jan": 1, "fev": 2, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "mai": 5, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "aug": 8, "set": 9, "sep": 9, "out": 10, "oct": 10, "nov": 11,
    "dez": 12, "dec": 12,
}


def parse_date(value: Any, now: datetime | None = None) -> datetime | None:
    """Converte ISO, epoch, 'dd-mm-aaaa', '12 dez 2026', 'há 3 dias', 'ontem',
    '2 weeks ago', '30+ dias' em datetime (naive, hora local)."""
    now = now or datetime.now()
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, (int, float)):
        ts = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(ts)
        except (OverflowError, OSError, ValueError):
            return None
    t = strip_accents(str(value)).strip()
    if not t:
        return None
    # ISO 8601
    iso = re.search(r"(\d{4})-(\d{2})-(\d{2})(?:[t ](\d{2}):(\d{2}))?", t)
    if iso:
        y, mo, d = int(iso.group(1)), int(iso.group(2)), int(iso.group(3))
        hh, mm = int(iso.group(4) or 0), int(iso.group(5) or 0)
        try:
            return datetime(y, mo, d, hh, mm)
        except ValueError:
            pass
    dmy = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b", t)
    if dmy:
        d, mo, y = int(dmy.group(1)), int(dmy.group(2)), int(dmy.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return datetime(y, mo, d)
        except ValueError:
            pass
    rfc = re.search(r"\b(\d{1,2}) ([a-z]{3}) (\d{4}) (\d{2}):(\d{2})", t)  # RSS pubDate
    if rfc and rfc.group(2) in _MESES:
        return datetime(int(rfc.group(3)), _MESES[rfc.group(2)], int(rfc.group(1)),
                        int(rfc.group(4)), int(rfc.group(5)))
    txt_month = re.search(r"\b(\d{1,2})\s*(?:de\s+)?([a-z]{3})[a-z]*\.?\s*(?:de\s+)?(\d{4})?", t)
    if txt_month and txt_month.group(2) in _MESES:
        d, mo = int(txt_month.group(1)), _MESES[txt_month.group(2)]
        y = int(txt_month.group(3)) if txt_month.group(3) else now.year
        try:
            dt = datetime(y, mo, d)
            return dt.replace(year=y - 1) if dt > now + timedelta(days=2) else dt
        except ValueError:
            pass
    if re.search(r"\b(hoje|today|agora|just now|acabad[oa] de)\b", t):
        return now
    if re.search(r"\b(ontem|yesterday)\b", t):
        return now - timedelta(days=1)
    rel = re.search(r"(\d+)\+?\s*(min|hora|hour|h\b|dia|day|d\b|semana|week|mes|month|ano|year)", t)
    if rel:
        n, unit = int(rel.group(1)), rel.group(2)
        delta = {
            "min": timedelta(minutes=n), "hora": timedelta(hours=n), "hour": timedelta(hours=n),
            "h": timedelta(hours=n), "dia": timedelta(days=n), "day": timedelta(days=n),
            "d": timedelta(days=n), "semana": timedelta(weeks=n), "week": timedelta(weeks=n),
            "mes": timedelta(days=30 * n), "month": timedelta(days=30 * n),
            "ano": timedelta(days=365 * n), "year": timedelta(days=365 * n),
        }[unit]
        return now - delta
    return None


def detect_regime(text: str) -> str:
    t = strip_accents(text)
    if re.search(r"hibrid|hybrid|misto", t):
        return "Híbrido"
    if re.search(r"teletrabalho|remot|remote|work from home|home ?office|100% online|full remote", t):
        return "Teletrabalho"
    if re.search(r"presencial|on-?site|no local", t):
        return "Presencial"
    return NAO_INDICADO


def detect_contracts(text: str) -> list[str]:
    t = strip_accents(text)
    out = []
    if re.search(r"full[- ]?time|tempo (inteiro|integral|completo)|horario completo", t):
        out.append("Tempo Inteiro")
    if re.search(r"part[- ]?time|tempo parcial|meio tempo|horario parcial", t):
        out.append("Part-Time")
    if re.search(r"termo certo|contrato a termo(?! incerto)|temporari|fixed[- ]term", t):
        out.append("Termo Certo")
    if re.search(r"termo incerto|sem termo|efetiv|efectiv|permanent|quadro", t):
        out.append("Termo Incerto / Efetivo")
    if re.search(r"recibos? verdes?|prestacao de servicos|freelanc|independente|contractor", t):
        out.append("Prestação de Serviços")
    if re.search(r"estagi|internship|trainee|iefp|ativar\.pt|est[aá]gio profissional", t):
        out.append("Estágio Profissional")
    return out


def classify_sector(text: str, portal: str = "") -> str:
    t = f" {strip_accents(text)} "
    if portal == "BEP":
        return "Setor Público"
    scores: dict[str, int] = {}
    for setor, kws in _SETOR_KEYWORDS.items():
        score = sum(2 if kw in t[:120] else 1 for kw in kws if kw in t)
        if score:
            scores[setor] = score
    if not scores:
        return "Tecnologia & IT" if portal in ("ITJobs", "Landing.jobs") else "Outros"
    return max(scores, key=scores.get)


def keyword_match(job: JobPosting, keyword: str, modo: str) -> bool:
    if not keyword.strip():
        return True
    hay = strip_accents(f"{job.titulo} {job.empresa} {job.descricao}")
    kw = strip_accents(keyword)
    if modo == "Frase exata":
        return kw in hay
    terms = [w for w in re.split(r"\W+", kw) if len(w) > 1]
    if not terms:
        return True
    if modo == "Qualquer termo":
        return any(w in hay for w in terms)
    return all(w in hay for w in terms)


def relevance(job: JobPosting, keyword: str, now: datetime | None = None) -> float:
    now = now or datetime.now()
    score = 0.0
    title = strip_accents(job.titulo)
    for w in re.split(r"\W+", strip_accents(keyword)):
        if len(w) > 1:
            score += 3 if w in title else (1 if w in strip_accents(job.descricao) else 0)
    if strip_accents(keyword) and strip_accents(keyword) in title:
        score += 5
    if job.data_publicacao:
        score += max(0.0, 3 - (now - job.data_publicacao).days / 10)
    if job.salario_min:
        score += 1
    return round(score, 2)


# --------------------------------------------------------------------------- #
# Parser HTML heurístico (resiliente a mudanças de layout)
# --------------------------------------------------------------------------- #
_CLASS_HINTS = {
    "empresa": ("company", "empresa", "employer", "recruiter", "entidade", "subtitle"),
    "localizacao": ("location", "local", "zona", "region", "city", "cidade", "distrito"),
    "data": ("date", "data", "time", "posted", "publicad"),
    "salario": ("salary", "salario", "wage", "remunera", "vencimento"),
}


def _find_by_class(node, hints: Iterable[str]) -> str:
    for el in node.find_all(True, limit=80):
        attrs = " ".join(el.get("class", []) + [el.get("data-testid", ""), el.get("itemprop", "")])
        attrs = attrs.lower()
        if any(h in attrs for h in hints):
            txt = clean_text(el.get_text(" "))
            if 1 < len(txt) < 160:
                return txt
    return ""


def extract_cards(html: str, base_url: str, href_pattern: str, portal: str,
                  title_selector: str | None = None, limit: int = 100) -> list[JobPosting]:
    """Encontra todos os <a> cujo href corresponde a ``href_pattern`` e extrai
    título/empresa/local/data/salário do bloco ("card") que os contém."""
    soup = BeautifulSoup(html, "lxml")
    rx = re.compile(href_pattern, re.I)
    jobs: list[JobPosting] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not rx.search(href):
            continue
        url = urljoin(base_url, href.split("#")[0])
        if url in seen:
            continue
        title = clean_text(a.get("title") or a.get_text(" "))
        if len(title) < 4 or title.lower() in {"ver mais", "ver oferta", "candidatar", "ler mais", "mais"}:
            continue
        # sobe até um contentor que seja um "card" (contém só esta oferta)
        card = a
        for _ in range(6):
            parent = card.parent
            if parent is None or parent.name in ("body", "html"):
                break
            n_links = len([x for x in parent.find_all("a", href=True) if rx.search(x["href"])
                           and urljoin(base_url, x["href"].split("#")[0]) != url])
            if n_links > 0 or len(parent.get_text(" ")) > 2500:
                break
            card = parent
        if title_selector:
            t_el = card.select_one(title_selector)
            if t_el and len(clean_text(t_el.get_text(" "))) > 3:
                title = clean_text(t_el.get_text(" "))
        seen.add(url)
        time_el = card.find("time")
        data_txt = (time_el.get("datetime") or time_el.get_text(" ")) if time_el else _find_by_class(card, _CLASS_HINTS["data"])
        card_text = clean_text(card.get_text(" "))
        if not data_txt:
            m = re.search(r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|h[aá] \d+ \w+|\b(hoje|ontem)\b", card_text, re.I)
            data_txt = m.group(0) if m else ""
        jobs.append(JobPosting(
            titulo=title,
            url=url,
            portal=portal,
            empresa=_find_by_class(card, _CLASS_HINTS["empresa"]),
            localizacao=_find_by_class(card, _CLASS_HINTS["localizacao"]),
            salario_texto=_find_by_class(card, _CLASS_HINTS["salario"]) or card_text,
            data_publicacao=parse_date(data_txt),
            descricao=card_text if card is not a else "",
        ))
        if len(jobs) >= limit:
            break
    return jobs


# --------------------------------------------------------------------------- #
# Coletor base
# --------------------------------------------------------------------------- #
class BaseScraper:
    key: str = "base"            # identificador interno
    name: str = "Base"           # nome visível
    homepage: str = ""
    color: str = "#64748B"       # cor da etiqueta do portal
    timeout: float = 15.0
    use_cloudscraper: bool = False   # tentar cloudscraper logo à primeira
    cloud_friendly: bool = True      # False => portal costuma bloquear IPs de datacenter
    nota: str = ""

    def __init__(self) -> None:
        self._metodo = "aiohttp"

    # ---- a implementar pelas subclasses ----------------------------------- #
    def search_url(self, q: SearchQuery) -> str:
        """URL da página de resultados do portal com os filtros atuais."""
        return self.homepage

    async def search(self, q: SearchQuery, session) -> list[JobPosting]:  # pragma: no cover
        raise NotImplementedError

    # ---- utilitários ------------------------------------------------------- #
    @staticmethod
    def enc(text: str) -> str:
        return quote_plus(text or "")

    def headers(self, accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8") -> dict:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": accept,
            "Accept-Language": "pt-PT,pt;q=0.9,en;q=0.7",
            "Cache-Control": "no-cache",
            "Referer": self.homepage or "https://www.google.pt/",
        }

    @staticmethod
    def _looks_blocked(status: int, text: str) -> bool:
        if status in (401, 403, 429, 999):
            return True
        head = text[:8000].lower()
        if any(m in head for m in _STRONG_BLOCK_MARKERS):
            return True
        if status == 503 or len(text) < 15000:
            return any(m in head for m in _BLOCK_MARKERS)
        return False

    extra_headers: dict = {}     # ex.: cookies exigidos pelo portal

    def _req_headers(self, accept: str, headers: dict | None) -> dict:
        h = self.headers(accept)
        h.update(self.extra_headers)
        h.update(headers or {})
        return h

    async def _aiohttp_req(self, session, method: str, url: str, params: dict | None, accept: str,
                           data: dict | None, headers: dict | None) -> tuple[int, str]:
        import aiohttp

        async with session.request(method, url, params=params, data=data,
                                   headers=self._req_headers(accept, headers),
                                   timeout=aiohttp.ClientTimeout(total=self.timeout),
                                   allow_redirects=True) as resp:
            raw = await resp.read()
            charset = resp.charset
            if not charset:
                m = re.search(rb'charset=["\']?([\w-]+)', raw[:3000])
                charset = m.group(1).decode() if m else "utf-8"
            try:
                return resp.status, raw.decode(charset, errors="replace")
            except LookupError:
                return resp.status, raw.decode("utf-8", errors="replace")

    def _cloudscraper_req(self, method: str, url: str, params: dict | None, accept: str,
                          data: dict | None, headers: dict | None) -> tuple[int, str]:
        import cloudscraper

        scraper = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows", "desktop": True})
        resp = scraper.request(method, url, params=params, data=data,
                               headers=self._req_headers(accept, headers), timeout=self.timeout)
        return resp.status_code, resp.text

    async def _playwright_get(self, url: str) -> tuple[int, str]:
        from playwright.async_api import async_playwright  # import opcional

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                ctx = await browser.new_context(user_agent=random.choice(USER_AGENTS), locale="pt-PT")
                page = await ctx.new_page()
                resp = await page.goto(url, timeout=self.timeout * 2000, wait_until="domcontentloaded")
                await page.wait_for_timeout(2500)
                return (resp.status if resp else 0), await page.content()
            finally:
                await browser.close()

    async def fetch(self, session, url: str, params: dict | None = None,
                    accept: str = "text/html,application/xhtml+xml,*/*;q=0.8",
                    method: str = "GET", data: dict | None = None, headers: dict | None = None) -> str:
        """Pedido resiliente: aiohttp → cloudscraper → Playwright (opcional, só GET)."""
        errors: list[str] = []
        if not self.use_cloudscraper:
            try:
                status, text = await self._aiohttp_req(session, method, url, params, accept, data, headers)
                if not self._looks_blocked(status, text) and status < 400:
                    self._metodo = "aiohttp"
                    return text
                errors.append(f"aiohttp HTTP {status}" + (" anti-bot" if status < 400 else ""))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"aiohttp {type(exc).__name__}")
        try:
            status, text = await asyncio.to_thread(self._cloudscraper_req, method, url, params, accept, data, headers)
            if not self._looks_blocked(status, text) and status < 400:
                self._metodo = "cloudscraper"
                return text
            errors.append(f"cloudscraper HTTP {status}" + (" anti-bot" if status < 400 else ""))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cloudscraper {type(exc).__name__}")
        if method != "GET":
            raise BlockedError("; ".join(errors))
        if os.getenv("ENABLE_PLAYWRIGHT", "0") == "1" and "json" not in accept:
            try:
                full = url
                if params:
                    full += ("&" if "?" in url else "?") + "&".join(f"{k}={quote_plus(str(v))}" for k, v in params.items())
                status, text = await self._playwright_get(full)
                if not self._looks_blocked(status, text):
                    self._metodo = "playwright"
                    return text
                errors.append(f"playwright HTTP {status}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"playwright {type(exc).__name__}")
        raise BlockedError("; ".join(errors))

    async def fetch_json(self, session, url: str, params: dict | None = None) -> Any:
        text = await self.fetch(session, url, params, accept="application/json,text/plain,*/*")
        return json.loads(text)

    async def run(self, q: SearchQuery, session) -> tuple[list[JobPosting], SourceStatus]:
        """Executa o coletor isolando qualquer falha num ``SourceStatus``."""
        t0 = time.perf_counter()
        try:
            jobs = await asyncio.wait_for(self.search(q, session), timeout=self.timeout * 2.5)
            jobs = [j.finalize() for j in jobs if j.titulo and j.url][: q.max_por_portal]
            estado = "ok" if jobs else "vazio"
            msg = f"{len(jobs)} vagas" if jobs else "Sem resultados para estes filtros"
            return jobs, SourceStatus(self.name, estado, len(jobs), msg, time.perf_counter() - t0, self._metodo)
        except BlockedError as exc:
            msg = f"Bloqueado/indisponível ({exc}). Use o link direto."
            return [], SourceStatus(self.name, "bloqueado", 0, msg, time.perf_counter() - t0, self._metodo)
        except asyncio.TimeoutError:
            return [], SourceStatus(self.name, "erro", 0, "Tempo limite excedido", time.perf_counter() - t0)
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {str(exc)[:160]}"
            return [], SourceStatus(self.name, "erro", 0, msg, time.perf_counter() - t0, self._metodo)


# --------------------------------------------------------------------------- #
# Deduplicação
# --------------------------------------------------------------------------- #
_STOP = re.compile(r"\b(m/f|h/m|m/h|f/m|\(m/f\)|\(h/m\)|m/f/d|urgente|novo|nova|pt|lda|s\.?a\.?|unipessoal)\b")


def _norm_key(text: str) -> str:
    t = _STOP.sub(" ", strip_accents(text))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def dedup_key(job: JobPosting) -> str:
    local = job.concelho or job.distrito or _norm_key(job.localizacao)
    base = f"{_norm_key(job.titulo)}|{_norm_key(job.empresa)}|{strip_accents(local)}"
    return hashlib.md5(base.encode()).hexdigest()[:12]


def _richness(job: JobPosting) -> int:
    return sum([bool(job.salario_min) * 3, bool(job.empresa) * 2, bool(job.concelho),
                bool(job.data_publicacao), len(job.descricao) > 80, bool(job.contratos)])


def deduplicate(jobs: list[JobPosting]) -> list[dict[str, Any]]:
    """Agrupa vagas iguais (título + empresa + concelho) de portais diferentes.
    Mantém o anúncio mais completo e anota os restantes portais/links."""
    groups: dict[str, list[JobPosting]] = {}
    for j in jobs:
        groups.setdefault(dedup_key(j), []).append(j)
    rows = []
    for key, grp in groups.items():
        grp.sort(key=_richness, reverse=True)
        main = grp[0]
        row = main.to_row()
        # completa campos em falta com os duplicados
        for other in grp[1:]:
            for f in ("empresa", "distrito", "concelho", "freguesia", "salario_texto"):
                if not row[f] and getattr(other, f):
                    row[f] = getattr(other, f)
            if row["salario_min"] is None and other.salario_min:
                row["salario_min"], row["salario_max"] = other.salario_min, other.salario_max
            if other.data_publicacao and (row["data_publicacao"] is None or other.data_publicacao > row["data_publicacao"]):
                row["data_publicacao"] = other.data_publicacao
        portais = list(dict.fromkeys(j.portal for j in grp))
        row["dedup_id"] = key
        row["portais"] = ", ".join(portais)
        row["n_portais"] = len(portais)
        row["outros_links"] = " | ".join(f"{j.portal}: {j.url}" for j in grp[1:])
        row["duplicado"] = len(portais) > 1  # repetições no mesmo portal só são fundidas
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- #
# RSS genérico e filtros locais
# --------------------------------------------------------------------------- #
def jobs_from_feed(text: str, portal: str, limit: int = 100) -> list[JobPosting]:
    """Converte um feed RSS/Atom em vagas (WordPress, portais com RSS)."""
    import feedparser

    feed = feedparser.parse(text)
    jobs = []
    for e in feed.entries[:limit]:
        desc = clean_text(e.get("summary") or e.get("description") or "")
        loc = ""
        m = re.search(r"(?:local(?:iza[cç][aã]o)?|zona|distrito)\s*:\s*([^|\n.;]{3,60})", desc, re.I)
        if m:
            loc = m.group(1)
        empresa = clean_text(e.get("author") or "")
        jobs.append(JobPosting(
            titulo=clean_text(e.get("title")), url=e.get("link", ""), portal=portal,
            empresa=empresa if len(empresa) < 60 else "", localizacao=loc or desc[:200],
            data_publicacao=parse_date(e.get("published") or e.get("updated")),
            descricao=desc, salario_texto=desc,
        ))
    return jobs


def apply_filters(jobs: list[JobPosting], q: SearchQuery, now: datetime | None = None) -> list[JobPosting]:
    """Aplica localmente TODOS os filtros (os portais só recebem palavra-chave/local)."""
    now = now or datetime.now()
    out = []
    for j in jobs:
        if not keyword_match(j, q.keyword, q.modo_keyword):
            continue
        if q.setores and j.setor not in q.setores:
            continue
        if q.distritos or q.concelhos or q.freguesias:
            if not j.distrito:
                if j.regime != "Teletrabalho":
                    continue
            elif q.freguesias and j.freguesia and j.freguesia not in q.freguesias:
                continue
            elif q.concelhos and j.concelho and j.concelho not in q.concelhos:
                continue
            elif q.concelhos and not j.concelho and j.distrito not in (q.distritos or ()):
                continue
            elif q.distritos and j.distrito not in q.distritos:
                continue
        if q.regime != "Todos":
            ok = j.regime == q.regime or (q.regime == "Presencial" and j.regime == NAO_INDICADO)
            if not ok:
                continue
        if q.contratos:
            if j.contratos:
                if not set(j.contratos) & set(q.contratos):
                    continue
            elif not q.incluir_sem_contrato:
                continue
        if j.salario_min:
            if max(j.salario_min, j.salario_max or 0) < q.salario_min:
                continue
        elif not q.incluir_sem_salario:
            continue
        if q.dias and j.data_publicacao and j.data_publicacao < now - timedelta(days=q.dias):
            continue
        out.append(j)
    return out
