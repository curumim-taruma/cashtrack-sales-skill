#!/usr/bin/env python3
"""
verify_csv.py — Hallucination/divergence checker for Cashtrack CSV.

For a given date, it:
  1) Loads pipeline_output_YYYYMMDD.json (source of truth)
  2) Loads leads_cashtrack_YYYYMMDD.csv (LLM output)
  3) Matches each CSV row to a source candidate (by id_busca_maps + fuzzy name)
  4) Verifies that:
     - empresa is grounded in pipeline candidates
     - id_busca_maps is one of the IDs the pipeline actually ran
     - email is either "não encontrado" or matches pipeline email_raw
     - telefone matches pipeline telefone (digits only)
     - decisor_nome is "não encontrado" or matches pipeline decisor_nome_raw
     - website domain matches pipeline website_maps
  5) Prints a structured report and exits non-zero if any issues were found
     (so it can gate Telegram delivery).

Usage:
  python3 verify_csv.py                # uses today
  python3 verify_csv.py 20260508       # specific date
  python3 verify_csv.py --strict       # treat warnings as failures too
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

BASE = Path("/data/.openclaw/workspace/cashtrack")

STOP_TOKENS = {
    "de", "da", "do", "dos", "das", "e", "&", "-", "|",
    "ltda", "me", "epp", "mei", "ltd", "sa",
}
NOT_FOUND = {"não encontrado", "não_encontrado", "nao encontrado", "nao_encontrado", ""}


def normalize_email(s: str) -> str:
    return (s or "").strip().lower().rstrip(".,;:")


def normalize_phone(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def name_tokens(s: str) -> set[str]:
    s = (s or "").lower()
    toks = re.findall(r"[a-záéíóúâêîôûãõç0-9]+", s)
    return {t for t in toks if t not in STOP_TOKENS and len(t) > 1}


def name_match(csv_name: str, pipe_name: str) -> bool:
    a = name_tokens(csv_name)
    b = name_tokens(pipe_name)
    if not a or not b:
        return False
    overlap = len(a & b) / max(1, len(a))
    return overlap >= 0.5


def domain_of(url: str) -> str:
    if not url:
        return ""
    m = re.search(r"https?://([^/]+)", url)
    d = (m.group(1) if m else url).lower().strip()
    if d.startswith("www."):
        d = d[4:]
    return d


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("date", nargs="?", default=date.today().strftime("%Y%m%d"))
    parser.add_argument("--strict", action="store_true",
                        help="Treat soft warnings (telefone/website mismatch) as failures.")
    args = parser.parse_args()

    pipe_path = BASE / f"pipeline_output_{args.date}.json"
    csv_path = BASE / f"leads_cashtrack_{args.date}.csv"

    if not pipe_path.exists():
        print(f"VERIFY: missing pipeline_output: {pipe_path}")
        return 2
    if not csv_path.exists():
        print(f"VERIFY: missing CSV: {csv_path}")
        return 2

    pipe = json.loads(pipe_path.read_text(encoding="utf-8"))
    candidates_by_id: dict[str, list[dict]] = {}
    candidates_by_cid: dict[str, dict] = {}
    for c in pipe.get("enriched_candidates", []):
        candidates_by_id.setdefault(c.get("id_busca_maps", ""), []).append(c)
        cid = c.get("candidate_id")
        if cid:
            candidates_by_cid[cid] = c
    valid_ids = set(candidates_by_id.keys())

    rows = list(csv.DictReader(open(csv_path, encoding="utf-8")))

    errors: list[str] = []        # hard issues — likely hallucination
    warnings: list[str] = []      # soft mismatches — might be normalization

    for i, r in enumerate(rows, 1):
        empresa = (r.get("empresa") or "").strip()
        bid = (r.get("id_busca_maps") or "").strip()
        cid = (r.get("candidate_id") or "").strip()
        tag = f"row {i} ({empresa[:35]})"

        if not empresa:
            errors.append(f"{tag}: empresa vazio")
            continue

        if bid and bid not in valid_ids:
            errors.append(f"{tag}: id_busca_maps '{bid}' inexistente no pipeline")
            continue

        # Prefer matching by candidate_id (Option A: pipeline-owned CSV).
        match = candidates_by_cid.get(cid) if cid else None
        if not match:
            # Fallback: fuzzy name match within id_busca_maps bucket (legacy CSVs).
            candidates_pool = candidates_by_id.get(bid, [])
            if not candidates_pool:
                candidates_pool = [c for cs in candidates_by_id.values() for c in cs]
            for c in candidates_pool:
                if name_match(empresa, c.get("nome_estabelecimento", "")):
                    match = c
                    break

        if not match:
            errors.append(
                f"{tag}: empresa não encontrada nos candidatos do pipeline "
                f"para id={bid or 'N/A'} — possível alucinação"
            )
            continue

        # ── email ────────────────────────────────────────────────────────
        csv_email = normalize_email(r.get("email", ""))
        pipe_email = normalize_email(match.get("email_raw", ""))
        csv_email_present = csv_email and csv_email not in NOT_FOUND
        pipe_email_present = pipe_email and pipe_email not in NOT_FOUND

        if csv_email_present and not pipe_email_present:
            errors.append(
                f"{tag}: email '{csv_email}' não está no pipeline (pipeline = não encontrado) "
                f"— possível alucinação"
            )
        elif csv_email_present and pipe_email_present and csv_email != pipe_email:
            errors.append(
                f"{tag}: email '{csv_email}' diverge do pipeline ('{pipe_email}')"
            )

        # ── telefone (warning only) ──────────────────────────────────────
        csv_phone = normalize_phone(r.get("telefone", ""))
        pipe_phone = normalize_phone(match.get("telefone", ""))
        if csv_phone and pipe_phone and csv_phone != pipe_phone:
            warnings.append(
                f"{tag}: telefone '{r.get('telefone','')}' diverge do pipeline "
                f"('{match.get('telefone','')}')"
            )

        # ── decisor_nome ─────────────────────────────────────────────────
        csv_dec = (r.get("decisor_nome") or "").strip().lower()
        pipe_dec = (match.get("decisor_nome_raw") or "").strip().lower()
        csv_dec_present = csv_dec and csv_dec not in NOT_FOUND
        pipe_dec_present = pipe_dec and pipe_dec not in NOT_FOUND
        if csv_dec_present and not pipe_dec_present:
            errors.append(
                f"{tag}: decisor_nome '{csv_dec}' inventado "
                f"(pipeline = não encontrado) — possível alucinação"
            )
        elif csv_dec_present and pipe_dec_present and not name_match(csv_dec, pipe_dec):
            errors.append(
                f"{tag}: decisor_nome '{csv_dec}' diverge do pipeline ('{pipe_dec}')"
            )

        # ── website (warning only — LLM often normalizes) ────────────────
        csv_dom = domain_of(r.get("website", ""))
        pipe_dom = domain_of(match.get("website_maps", ""))
        if csv_dom and pipe_dom and csv_dom != pipe_dom:
            warnings.append(
                f"{tag}: website '{r.get('website','')}' não bate com pipeline "
                f"('{match.get('website_maps','')}')"
            )

    print(f"VERIFY ({args.date}): {len(rows)} linhas verificadas")
    print(f"  erros (alucinação/divergência crítica): {len(errors)}")
    print(f"  warnings (normalização/formatação):    {len(warnings)}")
    for e in errors:
        print(f"  ✗ {e}")
    for w in warnings:
        print(f"  ⚠ {w}")

    fail = bool(errors) or (args.strict and bool(warnings))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
