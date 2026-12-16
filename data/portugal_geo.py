"""Divisão administrativa oficial de Portugal: Distrito/RA -> Concelho -> Freguesia.

Fonte primária: ``data/portugal_admin.json`` (CAOP 2021 — 20 distritos/RA,
308 concelhos, 3092 freguesias), incluído no repositório para funcionar
offline e sem depender de terceiros.

Opcionalmente, ``refresh_from_geoapi()`` reconstrói o ficheiro a partir da API
gratuita https://json.geoapi.pt/ (útil quando houver nova CAOP).
"""
from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).with_name("portugal_admin.json")
GEOAPI_BASE = "https://json.geoapi.pt"

REGIOES_AUTONOMAS = ("R.A. Açores", "R.A. Madeira")

# Nomes usados pela geoapi.pt / portais para as Regiões Autónomas.
_RA_ALIASES = {
    "região autónoma dos açores": "R.A. Açores",
    "regiao autonoma dos acores": "R.A. Açores",
    "açores": "R.A. Açores",
    "acores": "R.A. Açores",
    "região autónoma da madeira": "R.A. Madeira",
    "regiao autonoma da madeira": "R.A. Madeira",
    "madeira": "R.A. Madeira",
}


def strip_accents(text: str) -> str:
    """'Évora' -> 'evora' (minúsculas, sem acentos) para comparações robustas."""
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in norm if not unicodedata.combining(c)).lower().strip()


def _sort_key(name: str) -> str:
    return strip_accents(name)


@lru_cache(maxsize=1)
def load_admin() -> dict[str, dict[str, list[str]]]:
    """Devolve {distrito: {concelho: [freguesias]}} ordenado alfabeticamente."""
    with DATA_FILE.open(encoding="utf-8") as fh:
        raw = json.load(fh)["distritos"]
    continente = sorted((d for d in raw if d not in REGIOES_AUTONOMAS), key=_sort_key)
    ordered = continente + [ra for ra in REGIOES_AUTONOMAS if ra in raw]
    return {
        d: {c: sorted(raw[d][c], key=_sort_key) for c in sorted(raw[d], key=_sort_key)}
        for d in ordered
    }


def distritos() -> list[str]:
    return list(load_admin())


def concelhos(distritos_sel: list[str] | None = None) -> list[str]:
    """Concelhos dos distritos selecionados (todos se vazio/None)."""
    admin = load_admin()
    alvo = distritos_sel or list(admin)
    nomes = {c for d in alvo for c in admin.get(d, {})}
    return sorted(nomes, key=_sort_key)


def freguesias(concelhos_sel: list[str] | None, distritos_sel: list[str] | None = None) -> list[str]:
    """Freguesias dos concelhos selecionados. Devolve [] se nenhum concelho escolhido
    (evita listas de 3000+ itens na interface)."""
    if not concelhos_sel:
        return []
    admin = load_admin()
    alvo_d = distritos_sel or list(admin)
    out: set[str] = set()
    for d in alvo_d:
        for c in concelhos_sel:
            out.update(admin.get(d, {}).get(c, []))
    return sorted(out, key=_sort_key)


@lru_cache(maxsize=1)
def _concelho_index() -> dict[str, tuple[str, str]]:
    """'lisboa' -> ('Lisboa', 'Lisboa')  (nome normalizado -> (concelho, distrito))."""
    idx: dict[str, tuple[str, str]] = {}
    for d, cs in load_admin().items():
        for c in cs:
            idx[strip_accents(c)] = (c, d)
    return idx


@lru_cache(maxsize=1)
def _freguesia_index() -> dict[str, tuple[str, str, str]]:
    """Freguesias com nome único no país -> (freguesia, concelho, distrito)."""
    seen: dict[str, list[tuple[str, str, str]]] = {}
    for d, cs in load_admin().items():
        for c, fs in cs.items():
            for f in fs:
                seen.setdefault(strip_accents(f), []).append((f, c, d))
    return {k: v[0] for k, v in seen.items() if len(v) == 1 and len(k) > 4}


def _distrito_index() -> dict[str, str]:
    idx = {strip_accents(d): d for d in load_admin()}
    idx.update(_RA_ALIASES)
    return idx


def resolve_location(text: str | None) -> dict[str, str]:
    """Interpreta um texto livre de localização ('Porto', 'Lisboa, Portugal',
    'Vila Nova de Gaia - Porto', 'Funchal', 'Remoto') e devolve
    {'distrito', 'concelho', 'freguesia'} (strings vazias se desconhecido)."""
    result = {"distrito": "", "concelho": "", "freguesia": ""}
    if not text:
        return result
    raw = strip_accents(text)
    for sep in ("|", "/", ";", "(", ")", " - ", "–"):
        raw = raw.replace(sep, ",")
    parts = [p.strip(" .") for p in raw.split(",") if p.strip(" .")]
    parts = [p for p in parts if p not in {"portugal", "pt", "remoto", "remote", "teletrabalho", "hibrido"}]
    if not parts:
        return result

    c_idx, d_idx, f_idx = _concelho_index(), _distrito_index(), _freguesia_index()
    # 1) concelho exato (prioridade: é o nível mais útil)
    for p in parts:
        if p in c_idx:
            result["concelho"], result["distrito"] = c_idx[p]
            break
    # 2) distrito / região
    if not result["distrito"]:
        for p in parts:
            if p in d_idx:
                result["distrito"] = d_idx[p]
                break
    # 3) freguesia de nome único
    for p in parts:
        if p in f_idx:
            f, c, d = f_idx[p]
            if not result["concelho"] or result["concelho"] == c:
                result.update(freguesia=f, concelho=c, distrito=d)
                break
    # 4) procura por substring ('grande lisboa', 'lisboa area')
    if not result["distrito"]:
        joined = " ".join(parts)
        for key, (c, d) in sorted(c_idx.items(), key=lambda kv: -len(kv[0])):
            if len(key) > 3 and f" {key} " in f" {joined} ":
                result["concelho"], result["distrito"] = c, d
                break
    return result


def refresh_from_geoapi(timeout: int = 30) -> dict:
    """Reconstrói ``portugal_admin.json`` a partir de json.geoapi.pt.

    Chamar manualmente (``python -m data.portugal_geo --refresh``); nunca é
    executado automaticamente pela app, para não depender da rede no arranque.
    """
    import requests

    from urllib.parse import quote

    sess = requests.Session()
    sess.headers["User-Agent"] = "EmpregoRadarPortugal/1.0"
    municipios = sess.get(f"{GEOAPI_BASE}/municipios", timeout=timeout).json()
    out: dict[str, dict[str, list[str]]] = {}
    for mun in municipios:
        nome_m = mun.get("nome") if isinstance(mun, dict) else mun
        info = sess.get(f"{GEOAPI_BASE}/municipio/{quote(nome_m)}", timeout=timeout).json()
        nome_d = info.get("distrito") or info.get("Distrito") or ""
        nome_d = _RA_ALIASES.get(strip_accents(nome_d), nome_d)
        if not nome_d:  # Regiões autónomas não têm distrito na CAOP
            nuts = strip_accents(str(info.get("nuts1") or info.get("regiao") or ""))
            nome_d = "R.A. Açores" if "acores" in nuts else "R.A. Madeira"
        fr = sess.get(f"{GEOAPI_BASE}/municipio/{quote(nome_m)}/freguesias", timeout=timeout).json()
        out.setdefault(nome_d, {})[nome_m] = sorted(fr.get("freguesias", []), key=_sort_key)
    if sum(len(v) for v in out.values()) < 300:
        raise RuntimeError("Resposta incompleta da geoapi.pt — ficheiro local mantido.")
    payload = {"fonte": "json.geoapi.pt (CAOP)", "distritos": out}
    DATA_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    load_admin.cache_clear()
    _concelho_index.cache_clear()
    _freguesia_index.cache_clear()
    return payload


def stats() -> dict[str, int]:
    admin = load_admin()
    return {
        "distritos": len(admin),
        "concelhos": sum(len(c) for c in admin.values()),
        "freguesias": sum(len(f) for c in admin.values() for f in c.values()),
    }


if __name__ == "__main__":
    import sys

    if "--refresh" in sys.argv:
        refresh_from_geoapi()
    print(stats())
