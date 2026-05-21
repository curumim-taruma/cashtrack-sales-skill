#!/usr/bin/env python3
"""
merge_llm_scores.py — Option A merge step.

Reads:
  - leads_cashtrack_YYYYMMDD.csv  (factual fields written by pipeline.py)
  - llm_scores_YYYYMMDD.json      (LLM output, array of
        [{candidate_id, score_qualificacao, dor_identificada}, ...])

Writes back to leads_cashtrack_YYYYMMDD.csv with score_qualificacao and
dor_identificada filled in. Optionally drops rows below --min-score.

Why this exists:
  The LLM is no longer trusted to write factual fields (empresa, email,
  telefone, decisor, etc.). pipeline.py owns those. The LLM's contribution
  is purely the qualitative score and one-line dor. This script merges
  the two cleanly using the stable candidate_id key.

Exit codes:
  0  → ok, file rewritten
  2  → input file(s) missing or malformed
  3  → some rows had no matching score (those rows keep blank score/dor
       and a warning is logged, but exit is still 0 unless --strict).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

BASE = Path("/data/.openclaw/workspace/cashtrack")


def _log(msg: str) -> None:
    print(f"[merge_llm_scores] {msg}", file=sys.stderr)


def _norm_score(v: Any) -> str:
    """Coerce a score value to a string in {'1','2','3','4','5'} or ''."""
    if v is None:
        return ""
    try:
        n = int(float(str(v).strip()))
    except (ValueError, TypeError):
        return ""
    if 1 <= n <= 5:
        return str(n)
    return ""


def _norm_dor(v: Any) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if not s:
        return ""
    # Hard length cap to keep CSV well-formed.
    if len(s) > 280:
        s = s[:277].rstrip() + "..."
    return s


def _load_scores(scores_path: Path) -> dict[str, dict]:
    raw = json.loads(scores_path.read_text(encoding="utf-8"))
    # Accept either {"scores": [...]} or a bare array.
    arr = raw["scores"] if isinstance(raw, dict) and "scores" in raw else raw
    if not isinstance(arr, list):
        raise ValueError(f"{scores_path} did not contain a JSON array")
    by_id: dict[str, dict] = {}
    for entry in arr:
        if not isinstance(entry, dict):
            continue
        cid = str(entry.get("candidate_id", "")).strip()
        if not cid:
            continue
        by_id[cid] = {
            "score_qualificacao": _norm_score(entry.get("score_qualificacao")),
            "dor_identificada":   _norm_dor(entry.get("dor_identificada")),
        }
    return by_id


def merge(csv_path: Path, scores_path: Path, *,
          min_score: int = 0, strict: bool = False) -> dict:
    if not csv_path.exists():
        _log(f"CSV not found: {csv_path}")
        sys.exit(2)
    if not scores_path.exists():
        _log(f"Scores JSON not found: {scores_path}")
        sys.exit(2)

    scores_by_id = _load_scores(scores_path)
    _log(f"Loaded {len(scores_by_id)} score entries from {scores_path}")

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        fieldnames = reader.fieldnames or []

    if "candidate_id" not in fieldnames:
        _log(f"CSV missing candidate_id column; cannot merge: {csv_path}")
        sys.exit(2)

    matched = 0
    unmatched: list[str] = []
    dropped = 0
    out_rows: list[dict] = []

    for row in rows:
        cid = (row.get("candidate_id") or "").strip()
        s = scores_by_id.get(cid)
        if s:
            row["score_qualificacao"] = s["score_qualificacao"]
            row["dor_identificada"]   = s["dor_identificada"] or "NÃO DETERMINADA"
            matched += 1
        else:
            unmatched.append(cid or "<empty>")
            row.setdefault("score_qualificacao", "")
            row.setdefault("dor_identificada", "")

        # Apply min-score filter (rows without a score are kept only if min_score==0).
        sv = row.get("score_qualificacao", "")
        try:
            score_int = int(sv) if sv else 0
        except ValueError:
            score_int = 0
        if min_score and score_int < min_score:
            dropped += 1
            continue
        out_rows.append(row)

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(out_rows)

    stats = {
        "rows_in":   len(rows),
        "rows_out":  len(out_rows),
        "matched":   matched,
        "unmatched": unmatched,
        "dropped_below_min_score": dropped,
        "min_score": min_score,
    }
    _log(json.dumps(stats, ensure_ascii=False))

    if strict and unmatched:
        sys.exit(3)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    ap.add_argument("--csv",  type=Path, default=None,
                    help="Path to base CSV (default: BASE/leads_cashtrack_DATE.csv)")
    ap.add_argument("--scores", type=Path, default=None,
                    help="Path to LLM scores JSON (default: BASE/llm_scores_DATE.json)")
    ap.add_argument("--min-score", type=int, default=0,
                    help="Drop rows whose score is below this (0=keep all). Default 0.")
    ap.add_argument("--strict", action="store_true",
                    help="Exit code 3 if any candidate_id was unmatched.")
    args = ap.parse_args()

    csv_path    = args.csv    or BASE / f"leads_cashtrack_{args.date}.csv"
    scores_path = args.scores or BASE / f"llm_scores_{args.date}.json"
    merge(csv_path, scores_path, min_score=args.min_score, strict=args.strict)


if __name__ == "__main__":
    main()
