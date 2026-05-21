#!/usr/bin/env python3
"""
Cashtrack lead generation pipeline — deterministic phase A/B/C runner.

Phases handled by this script (no LLM):
  A) google_maps discovery — 2 core searches per run, saves raw JSONL
  B) google_news market context — saves raw context JSON
  C) google enrichment per candidate — email, decision-maker, website

The LLM reads pipeline_output_YYYYMMDD.json and:
  - Scores each enriched candidate (1-5)
  - Writes dor_identificada per lead
  - Produces CSV and summary

Usage:
  python3 pipeline.py                        # uses today's date, 2 core Maps searches
  python3 pipeline.py --date 20260417        # specific date
  python3 pipeline.py --dry-run              # print plan only, no API calls
  python3 pipeline.py --enrich-top 3        # enrich top-N candidates per search (default 5)
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from subprocess import run, PIPE

# ── Paths ──────────────────────────────────────────────────────────────────
BASE         = Path('/data/.openclaw/workspace-cashtrack/cashtrack')
SCRIPTS      = Path('/data/.openclaw/workspace-cashtrack/cashtrack/scripts')
SERP         = Path('/data/.openclaw/workspace/skills/serpapi/scripts/serp.py')
ROTATION     = BASE / 'search_rotation_state.json'
PERF_HISTORY = BASE / 'search_performance_history.jsonl'

# ── Rotating search pools ──────────────────────────────────────────────────
# We pick 8 core + 4 exploratory from larger pools and persist pointers in ROTATION.
CORE_POOL = [
    {"segmento": "clínica estética",        "cidade": "São Paulo",    "estado": "SP"},
    {"segmento": "salão de beleza",          "cidade": "Curitiba",     "estado": "PR"},
    {"segmento": "academia fitness",         "cidade": "Belo Horizonte","estado": "MG"},
    {"segmento": "pet shop",                 "cidade": "Campinas",     "estado": "SP"},
    {"segmento": "clínica odontológica",     "cidade": "Manaus",       "estado": "AM"},
    {"segmento": "clínica de fisioterapia",  "cidade": "Rio de Janeiro","estado": "RJ"},
    {"segmento": "escola infantil",          "cidade": "São Paulo",    "estado": "SP"},
    {"segmento": "restaurante delivery",     "cidade": "Curitiba",     "estado": "PR"},
    {"segmento": "clínica de estética",      "cidade": "Brasília",     "estado": "DF"},
    {"segmento": "salão de beleza",          "cidade": "Porto Alegre", "estado": "RS"},
    {"segmento": "academia",                 "cidade": "Recife",       "estado": "PE"},
    {"segmento": "pet shop",                 "cidade": "Salvador",     "estado": "BA"},
    {"segmento": "clínica odontológica",     "cidade": "Fortaleza",    "estado": "CE"},
    {"segmento": "clínica de fisioterapia",  "cidade": "Goiânia",      "estado": "GO"},
    {"segmento": "escola infantil",          "cidade": "Campinas",     "estado": "SP"},
    {"segmento": "restaurante delivery",     "cidade": "Florianópolis","estado": "SC"},
]
EXPLORATORY_POOL = [
    {"segmento": "salão de manicure",        "cidade": "Joinville",    "estado": "SC"},
    {"segmento": "estúdio de pilates",       "cidade": "Florianópolis","estado": "SC"},
    {"segmento": "assistência técnica celular","cidade": "Curitiba",   "estado": "PR"},
    {"segmento": "escritório contabilidade", "cidade": "Porto Alegre", "estado": "RS"},
    {"segmento": "studio de sobrancelhas",   "cidade": "São Paulo",    "estado": "SP"},
    {"segmento": "barbearia",                "cidade": "Belo Horizonte","estado": "MG"},
    {"segmento": "lava jato",                "cidade": "Curitiba",     "estado": "PR"},
    {"segmento": "clínica veterinária",      "cidade": "Campinas",     "estado": "SP"},
]
CORE_PER_RUN = 2
EXP_PER_RUN = 0

# google_news queries for market context (Phase B)
NEWS_QUERIES = [
    "gestao financeira PME Brasil 2026",
    "fluxo de caixa pequenas empresas dificuldades",
    "controle financeiro microempresa Brasil",
]


def log(msg: str):
    ts = datetime.now().strftime('%H:%M:%S')
    print(f"[{ts}] {msg}", flush=True)


def _pick_rotating(pool: list[dict], count: int, start: int) -> tuple[list[dict], int]:
    """Pick `count` items from pool with wrap-around starting at `start`."""
    n = len(pool)
    if n == 0:
        return [], start
    picked = [pool[(start + i) % n] for i in range(count)]
    next_start = (start + count) % n
    return picked, next_start


def get_daily_searches() -> tuple[list[dict], list[dict]]:
    """
    Return (core_searches, exploratory_searches) with persisted rotation pointers.
    State file is intentionally separate from daily output files.
    """
    state = {"core_idx": 0, "exp_idx": 0}
    if ROTATION.exists():
        try:
            loaded = json.loads(ROTATION.read_text(encoding='utf-8'))
            state["core_idx"] = int(loaded.get("core_idx", 0))
            state["exp_idx"] = int(loaded.get("exp_idx", 0))
        except Exception:
            pass

    core, next_core = _pick_rotating(CORE_POOL, CORE_PER_RUN, state["core_idx"])
    exp, next_exp = _pick_rotating(EXPLORATORY_POOL, EXP_PER_RUN, state["exp_idx"])

    new_state = {
        "core_idx": next_core,
        "exp_idx": next_exp,
        "updated_at": datetime.now().isoformat(),
        "last_selection": {
            "core": [f"{s['segmento']} {s['cidade']} {s['estado']}" for s in core],
            "exploratory": [f"{s['segmento']} {s['cidade']} {s['estado']}" for s in exp],
        }
    }
    try:
        ROTATION.write_text(json.dumps(new_state, ensure_ascii=False, indent=2), encoding='utf-8')
    except Exception as e:
        log(f"  ✗ rotation state write failed: {e}")

    return core, exp


def serp_call(engine: str, query: str, extra_args: list[str] = None, dry_run=False) -> dict | None:
    """Call serp.py (SerpAPI) — used ONLY for google_maps (Phase A)."""
    cmd = ['python3', str(SERP), engine, query,
           '--gl', 'br', '--hl', 'pt', '--num', '10']
    if extra_args:
        cmd += extra_args
    if dry_run:
        log(f"  [DRY/serp] {engine}: {query!r}")
        return None
    try:
        result = run(cmd, stdout=PIPE, stderr=PIPE, timeout=30)
        if result.returncode != 0:
            log(f"  ✗ serp error: {result.stderr.decode()[:200]}")
            return None
        return json.loads(result.stdout)
    except Exception as e:
        log(f"  ✗ serp exception: {e}")
        return None


def brave_search(query: str, count: int = 10, freshness: str = None,
                 news: bool = False, dry_run: bool = False) -> list[dict]:
    """
    Call Brave Search API. Returns list of result dicts with keys:
    title, url, description (web) or title, url, description, age (news).
    Uses BRAVE_API_KEY env var.
    """
    if dry_run:
        log(f"  [DRY/brave] {'news' if news else 'web'}: {query!r}")
        return []

    from urllib.request import urlopen, Request
    from urllib.parse import urlencode
    from urllib.error import HTTPError

    api_key = os.environ.get('BRAVE_API_KEY', '')
    if not api_key:
        log("  ✗ BRAVE_API_KEY not set")
        return []

    endpoint = 'https://api.search.brave.com/res/v1/news/search' if news \
               else 'https://api.search.brave.com/res/v1/web/search'

    # Brave has a 300-char query limit and limited operator support
    query = query[:280]
    params = {'q': query, 'count': count, 'country': 'BR', 'search_lang': 'pt-br'}
    if freshness and not news:
        params['freshness'] = freshness

    url = f"{endpoint}?{urlencode(params)}"
    req = Request(url, headers={
        'Accept': 'application/json',
        'X-Subscription-Token': api_key,
    })
    try:
        with urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
        if news:
            return [
                {'title': r.get('title', ''), 'url': r.get('url', ''),
                 'description': r.get('description', ''), 'age': r.get('age', '')}
                for r in data.get('results', [])
            ]
        else:
            return [
                {'title': r.get('title', ''), 'url': r.get('url', ''),
                 'description': r.get('description', '')}
                for r in data.get('web', {}).get('results', [])
            ]
    except HTTPError as e:
        log(f"  ✗ brave HTTP {e.code}: {e.reason}")
        return []
    except Exception as e:
        log(f"  ✗ brave exception: {e}")
        return []


def extract_maps_results(raw: dict, id_busca: str, search_meta: dict) -> list[dict]:
    """Extract structured candidates from a google_maps response."""
    candidates = []
    results = raw.get('local_results', [])
    sid = raw.get('search_metadata', {}).get('id', '')
    total = len(results)
    for r in results:
        candidates.append({
            "id_busca_maps":     id_busca,
            "serpapi_search_id": sid,
            "total_results_maps": total,
            "query_literal":     search_meta.get('query', ''),
            "segmento":          search_meta.get('segmento', ''),
            "cidade":            search_meta.get('cidade', ''),
            "estado":            search_meta.get('estado', ''),
            "rank":              r.get('position', 0),
            "nome_estabelecimento": r.get('title', ''),
            "telefone":          r.get('phone', 'não encontrado'),
            "website_maps":      r.get('website', 'não encontrado'),
            "endereco_snippet":  r.get('address', ''),
            "rating":            r.get('rating'),
            "reviews":           r.get('reviews'),
            "type":              r.get('type', ''),
        })
    return candidates


def run_phase_a(searches: list[dict], jsonl_path: Path, dry_run=False) -> list[dict]:
    """Phase A: google_maps discovery. Returns all candidates."""
    log("=== PHASE A: Discovery (google_maps) ===")
    all_candidates = []

    for i, s in enumerate(searches):
        id_type = 'core' if i < CORE_PER_RUN else 'exp'
        id_num  = i + 1 if id_type == 'core' else i - CORE_PER_RUN + 1
        id_busca = f"{id_type}-{id_num:02d}"
        query = f"{s['segmento']} {s['cidade']} {s['estado']}"
        log(f"  [{id_busca}] {query}")

        raw = serp_call('google_maps', query, dry_run=dry_run)
        if raw is None:
            # No results or error
            entry = {
                "id_busca_maps": id_busca,
                "serpapi_search_id": "",
                "total_results_maps": 0,
                "query_literal": query,
                "segmento": s['segmento'],
                "cidade": s['cidade'],
                "estado": s['estado'],
                "rank": 0,
                "nome_estabelecimento": "NENHUM_RESULTADO_UTIL",
                "notes": "API error or dry-run",
            }
            candidates = [entry]
        else:
            candidates = extract_maps_results(raw, id_busca, {**s, 'query': query})
            if not candidates:
                candidates = [{
                    "id_busca_maps": id_busca,
                    "serpapi_search_id": raw.get('search_metadata', {}).get('id', ''),
                    "total_results_maps": 0,
                    "query_literal": query,
                    "nome_estabelecimento": "NENHUM_RESULTADO_UTIL",
                    "notes": "google_maps returned 0 local_results",
                }]
            log(f"    → {len(candidates)} results | serpapi_id={candidates[0].get('serpapi_search_id','')[:8]}…")

        all_candidates.extend(candidates)

        # Append to JSONL immediately
        if not dry_run:
            with open(jsonl_path, 'a', encoding='utf-8') as f:
                for c in candidates:
                    f.write(json.dumps(c, ensure_ascii=False) + '\n')

        time.sleep(0.5)  # Rate limit

    log(f"Phase A done: {len(all_candidates)} total candidates across {len(searches)} searches")
    return all_candidates


def run_phase_b(context_path: Path, dry_run=False) -> list[dict]:
    """Phase B: market context via Brave News (free, no SerpAPI quota)."""
    log("=== PHASE B: Market context (Brave News) ===")
    context_items = []
    for query in NEWS_QUERIES:
        log(f"  news: {query!r}")
        results = brave_search(query, count=5, freshness='pm', news=True, dry_run=dry_run)
        for r in results:
            context_items.append({
                "query": query,
                "title": r.get('title', ''),
                "snippet": r.get('description', ''),
                "source": r.get('url', ''),
                "date": r.get('age', ''),
            })
        time.sleep(0.3)

    if not dry_run:
        context_path.write_text(json.dumps(context_items, ensure_ascii=False, indent=2))
    log(f"Phase B done: {len(context_items)} news items (Brave)")
    return context_items


def run_phase_c(candidates: list[dict], top_n: int, dry_run=False) -> list[dict]:
    """Phase C: google enrichment per candidate (email + decision-maker)."""
    log(f"=== PHASE C: Enrichment (google, top {top_n} per id_busca_maps) ===")

    # Group by id_busca_maps, pick top_n real candidates each
    from collections import defaultdict
    by_id = defaultdict(list)
    for c in candidates:
        if c.get('nome_estabelecimento') != 'NENHUM_RESULTADO_UTIL':
            by_id[c['id_busca_maps']].append(c)

    enriched = []
    for id_busca, group in sorted(by_id.items()):
        to_enrich = group[:top_n]
        log(f"  [{id_busca}] enriching {len(to_enrich)} candidates")
        for c in to_enrich:
            nome = c.get('nome_estabelecimento', '')
            cidade = c.get('cidade', '')
            website = c.get('website_maps', 'não encontrado')
            domain = ''
            if website and website != 'não encontrado':
                m = re.search(r'https?://([^/]+)', website)
                if m:
                    domain = m.group(1)

            enrichment = dict(c)  # Start with all maps data

            # a) Email search (Brave web — no SerpAPI quota)
            # Keep queries simple: Brave doesn't support site:, OR, or long quoted strings
            nome_short = nome[:60]  # Truncate very long names
            email_query = f'{nome_short} email contato {cidade}'
            log(f"    email: {email_query!r}")
            brave_results = brave_search(email_query, count=5, dry_run=dry_run)
            email_found = 'não encontrado'
            email_source = ''
            if brave_results:
                text = ' '.join(r.get('title','') + ' ' + r.get('description','') for r in brave_results)
                emails = re.findall(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}', text)
                blacklist = {'brave.com', 'example.com', 'sentry.io', 'googleapis.com'}
                for e in emails:
                    domain_part = e.split('@')[-1].lower()
                    if domain_part not in blacklist and len(e) < 80:
                        email_found = e.lower().strip().rstrip('.,;:')
                        email_source = 'brave_enrichment'
                        break
            enrichment['email_raw'] = email_found
            enrichment['email_source'] = email_source
            time.sleep(0.3)

            # b) Decision-maker search (Brave web — no SerpAPI quota)
            decisor_query = f'{nome_short} proprietário sócio {cidade}'
            log(f"    decisor: {decisor_query!r}")
            brave_dec_results = brave_search(decisor_query, count=5, dry_run=dry_run)
            decisor_nome = 'não encontrado'
            decisor_cargo = 'não encontrado'
            raw_dec = {'organic_results': [{'snippet': r.get('description',''), 'title': r.get('title','')} for r in brave_dec_results]}
            if brave_dec_results:
                # Search organic results for person + role patterns
                cargo_terms = ['proprietári', 'sóci', 'gerent', 'diretor', 'fundador', 'responsável', 'dono', 'dona']
                for r in raw_dec.get('organic_results', [])[:8]:
                    snippet = (r.get('snippet', '') + ' ' + r.get('title', '')).replace('\n', ' ')
                    # Look for "Cargo Nome Sobrenome" or "Nome Sobrenome, cargo"
                    for pattern in [
                        r'(?:proprietári[oa]|sóci[oa]|gerent[ea]|diretora?|fundadora?|responsável|dono|dona)[:\s]+([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÇ][a-záéíóúâêîôûãõç]+(?:\s+[A-ZÁÉÍÓÚÂÊÎÔÛÃÕÇ][a-záéíóúâêîôûãõç]+){1,3})',
                        r'([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÇ][a-záéíóúâêîôûãõç]+(?:\s+(?:de|da|do|dos|das)\s+)?[A-ZÁÉÍÓÚÂÊÎÔÛÃÕÇ][a-záéíóúâêîôûãõç]+(?:\s+[A-ZÁÉÍÓÚÂÊÎÔÛÃÕÇ][a-záéíóúâêîôûãõç]+)?)[,\s]+(?:proprietári[oa]|sóci[oa]|gerent[ea]|diretora?|fundadora?)',
                    ]:
                        m = re.search(pattern, snippet, re.IGNORECASE)
                        if m:
                            candidate = m.group(1).strip()
                            # Sanity check: at least 2 words, not a company keyword
                            words = candidate.split()
                            skip_words = {'clínica', 'salão', 'academia', 'restaurante', 'escola', 'studio', 'estúdio', 'pet', 'loja'}
                            if len(words) >= 2 and words[0].lower() not in skip_words:
                                decisor_nome = candidate
                                decisor_cargo = 'proprietário/sócio'
                                break
                    if decisor_nome != 'não encontrado':
                        break
            enrichment['decisor_nome_raw'] = decisor_nome
            enrichment['decisor_cargo_raw'] = decisor_cargo
            time.sleep(0.3)

            # c) Website classification
            w = website.lower() if website != 'não encontrado' else ''
            if not w or w == 'não encontrado':
                enrichment['website_classificacao'] = 'não_encontrado'
            elif any(x in w for x in ['instagram.com', 'facebook.com', 'linkedin.com', 'twitter.com', 'tiktok.com']):
                enrichment['website_classificacao'] = 'social'
            elif any(x in w for x in ['wa.me', 'whatsapp.com', 't.me']):
                enrichment['website_classificacao'] = 'mensageria'
            elif any(x in w for x in ['guiamais', 'telelistas', 'yellowpages', 'foursquare', 'tripadvisor', 'yelp']):
                enrichment['website_classificacao'] = 'diretorio'
            elif 'wix.com' in w or 'wixsite.com' in w or 'sites.google.com' in w:
                enrichment['website_classificacao'] = 'site_oficial'  # Hosted builder = official
            else:
                enrichment['website_classificacao'] = 'site_oficial'

            # d) Porte estimado from reviews count
            reviews = c.get('reviews') or 0
            if reviews > 300:
                enrichment['porte_estimado'] = 'EPP'
            elif reviews > 50:
                enrichment['porte_estimado'] = 'ME'
            else:
                enrichment['porte_estimado'] = 'MEI'

            enriched.append(enrichment)

    log(f"Phase C done: {len(enriched)} enriched candidates")
    return enriched


def load_history_dedup(csv_glob='leads_cashtrack_*.csv') -> set[str]:
    """Return set of known empresa names + emails from past CSVs."""
    import csv, glob
    seen = set()
    for path in glob.glob(str(BASE / csv_glob)):
        try:
            with open(path, encoding='utf-8') as f:
                for row in csv.DictReader(f):
                    if row.get('empresa'):
                        seen.add(row['empresa'].strip().lower())
                    if row.get('email') and row['email'] not in ('não encontrado', ''):
                        seen.add(row['email'].strip().lower())
        except Exception:
            pass
    return seen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', default=date.today().strftime('%Y%m%d'))
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--enrich-top', type=int, default=5)
    args = parser.parse_args()

    date_str  = args.date
    date_disp = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}"
    jsonl_path   = BASE / f'discovery_candidates_{date_str}.jsonl'
    context_path = BASE / f'context_news_{date_str}.json'
    output_path  = BASE / f'pipeline_output_{date_str}.json'

    log(f"Cashtrack pipeline — date={date_str} dry_run={args.dry_run} enrich_top={args.enrich_top}")

    # Clear JSONL for fresh start
    if not args.dry_run and jsonl_path.exists():
        jsonl_path.unlink()
        log(f"Cleared {jsonl_path.name}")

    core_searches, exploratory_searches = get_daily_searches()
    all_searches = core_searches + exploratory_searches  # 2 core only
    log("Rotation selected:")
    for i, s in enumerate(all_searches, start=1):
        grp = "core" if i <= CORE_PER_RUN else "exp"
        log(f"  [{grp}] {s['segmento']} {s['cidade']} {s['estado']}")

    # Phase A
    candidates = run_phase_a(all_searches, jsonl_path, dry_run=args.dry_run)

    # Phase B
    context = run_phase_b(context_path, dry_run=args.dry_run)

    # Dedup against history
    seen = load_history_dedup(f'leads_cashtrack_*.csv')
    fresh = [c for c in candidates
             if c.get('nome_estabelecimento') != 'NENHUM_RESULTADO_UTIL'
             and c.get('nome_estabelecimento', '').strip().lower() not in seen]
    log(f"After dedup: {len(fresh)}/{len(candidates)} fresh candidates")

    # Phase C
    enriched = run_phase_c(fresh, top_n=args.enrich_top, dry_run=args.dry_run)

    # Build output for LLM
    output = {
        "date": date_disp,
        "run_timestamp": datetime.now().isoformat(),
        "stats": {
            "total_candidates": len(candidates),
            "fresh_after_dedup": len(fresh),
            "enriched": len(enriched),
            "searches_run": len(all_searches),
            "ids_with_results": len(set(
                c['id_busca_maps'] for c in candidates
                if c.get('nome_estabelecimento') != 'NENHUM_RESULTADO_UTIL'
            )),
        },
        "searches_run": [
            {
                "id_busca_maps": f"{'core' if i < CORE_PER_RUN else 'exp'}-{(i+1 if i < CORE_PER_RUN else i-CORE_PER_RUN+1):02d}",
                "query": f"{s['segmento']} {s['cidade']} {s['estado']}",
                "segmento": s['segmento'],
                "cidade": s['cidade'],
                "estado": s['estado'],
            }
            for i, s in enumerate(all_searches)
        ],
        "market_context": context,
        "enriched_candidates": enriched,
        "jsonl_path": str(jsonl_path),
        "context_path": str(context_path),
        "output_path": str(output_path),
        "csv_path": str(BASE / f'leads_cashtrack_{date_str}.csv'),
        "summary_path": str(BASE / f'summary_{date_str}.txt'),
    }

    if not args.dry_run:
        output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2))
        log(f"Output written to {output_path}")

    # Print compact summary for LLM context
    print("\n" + "="*60)
    print("PIPELINE COMPLETE — LLM HANDOFF SUMMARY")
    print("="*60)
    print(json.dumps({
        "status": "ok",
        "date": date_disp,
        "stats": output["stats"],
        "output_json": str(output_path),
        "csv_to_write": str(BASE / f'leads_cashtrack_{date_str}.csv'),
        "summary_to_write": str(BASE / f'summary_{date_str}.txt'),
        "next_step": (
            f"Read {output_path}, score each enriched_candidate (1-5 per scoring rubric), "
            "add dor_identificada, write CSV and summary sections 1-18."
        ),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
