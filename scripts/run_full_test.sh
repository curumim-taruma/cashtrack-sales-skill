#!/usr/bin/env bash
set -euo pipefail

# Full test runner:
# 1) run unit tests for selection logic
# 2) run pipeline with real API calls
# 3) print final top candidates + backups
#
# Usage:
#   ./scripts/run_full_test.sh
#   ./scripts/run_full_test.sh --enrich-top 2 --strong-top 3 --backup-top 5

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIPELINE_PATH="${REPO_ROOT}/scripts/pipeline.py"
TEST_PATH="${REPO_ROOT}/scripts/test_pipeline_selection.py"

ENRICH_TOP=2
STRONG_TOP=3
BACKUP_TOP=5
DATE_STR="$(date +%Y%m%d)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --enrich-top) ENRICH_TOP="$2"; shift 2 ;;
    --strong-top) STRONG_TOP="$2"; shift 2 ;;
    --backup-top) BACKUP_TOP="$2"; shift 2 ;;
    --date) DATE_STR="$2"; shift 2 ;;
    *) echo "Unknown arg: $1"; exit 1 ;;
  esac
done

echo "== 1) Unit tests =="
python3 "${TEST_PATH}"

echo ""
echo "== 2) Full pipeline run =="
python3 "${PIPELINE_PATH}" --date "${DATE_STR}" --enrich-top "${ENRICH_TOP}" --strong-top "${STRONG_TOP}" --backup-top "${BACKUP_TOP}"

OUTPUT_JSON="/data/.openclaw/workspace/cashtrack/pipeline_output_${DATE_STR}.json"
if [[ ! -f "${OUTPUT_JSON}" ]]; then
  echo "ERROR: output not found at ${OUTPUT_JSON}"
  exit 1
fi

echo ""
echo "== 3) Final candidates (A-tier + backups) =="
DATE_STR="${DATE_STR}" python3 - <<'PY'
import json
import os

date_str = os.environ["DATE_STR"]
path = f"/data/.openclaw/workspace/cashtrack/pipeline_output_{date_str}.json"
d = json.load(open(path, encoding="utf-8"))

def show(label, arr):
    print(f"\n{label} ({len(arr)}):")
    if not arr:
        print("  - none")
        return
    for i, c in enumerate(arr, 1):
        print(
            f"  {i}. {c.get('nome_estabelecimento','?')} | {c.get('cidade','?')} | "
            f"overall={c.get('overall_conf','?')} | identity={c.get('identity_conf','?')} | "
            f"role={c.get('role_conf','?')} | reach={c.get('reachability_conf','?')} | "
            f"linkedin={'yes' if c.get('decisor_linkedin_url') else 'no'} | "
            f"email={c.get('email_raw','não encontrado')}"
        )

show("A-tier (top strong)", d.get("top_strong_candidates", []))
show("Backups", d.get("backup_candidates", []))

enriched = d.get("enriched_candidates", [])
linkedin_hits = sum(1 for c in enriched if c.get("decisor_linkedin_url"))
print(f"\nLinkedIn hit-rate: {linkedin_hits}/{len(enriched) if enriched else 0}")
print(f"selection_stats: {d.get('selection_stats', {})}")
PY

echo ""
echo "== 4) Generate test CSV + summary from this run =="
DATE_STR="${DATE_STR}" python3 - <<'PY'
import csv
import json
import os
from datetime import datetime

date_str = os.environ["DATE_STR"]
base = "/data/.openclaw/workspace/cashtrack"
pipeline_path = f"{base}/pipeline_output_{date_str}.json"
csv_path = f"{base}/leads_cashtrack_test_{date_str}.csv"
summary_path = f"{base}/summary_test_{date_str}.txt"

d = json.load(open(pipeline_path, encoding="utf-8"))
a_tier = d.get("top_strong_candidates", [])
backup = d.get("backup_candidates", [])
rows = a_tier + backup

headers = [
    "empresa","email","telefone","website","website_classificacao","segmento","cidade","estado",
    "id_busca_maps","decisor_nome","decisor_cargo","decisor_linkedin_url","decisor_linkedin_headline",
    "identity_conf","role_conf","reachability_conf","business_fit_conf","overall_conf",
    "canal_contato_preferido","personalizacao_1linha"
]

with open(csv_path, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=headers)
    w.writeheader()
    for c in rows:
        w.writerow({
            "empresa": c.get("nome_estabelecimento",""),
            "email": c.get("email_raw","não encontrado"),
            "telefone": c.get("telefone","não encontrado"),
            "website": c.get("website_maps","não encontrado"),
            "website_classificacao": c.get("website_classificacao",""),
            "segmento": c.get("segmento",""),
            "cidade": c.get("cidade",""),
            "estado": c.get("estado",""),
            "id_busca_maps": c.get("id_busca_maps",""),
            "decisor_nome": c.get("decisor_nome_raw","não encontrado"),
            "decisor_cargo": c.get("decisor_cargo_raw","não encontrado"),
            "decisor_linkedin_url": c.get("decisor_linkedin_url",""),
            "decisor_linkedin_headline": c.get("decisor_linkedin_headline",""),
            "identity_conf": c.get("identity_conf",""),
            "role_conf": c.get("role_conf",""),
            "reachability_conf": c.get("reachability_conf",""),
            "business_fit_conf": c.get("business_fit_conf",""),
            "overall_conf": c.get("overall_conf",""),
            "canal_contato_preferido": c.get("canal_contato_preferido",""),
            "personalizacao_1linha": c.get("personalizacao_1linha",""),
        })

lines = []
lines.append(f"SUMMARY TEST - CASHTRACK - {date_str}")
lines.append(f"Gerado em: {datetime.now().isoformat()}")
lines.append("")
lines.append("1) Resultado do teste")
lines.append(f"- A-tier: {len(a_tier)}")
lines.append(f"- Backups: {len(backup)}")
lines.append(f"- Total no CSV de teste: {len(rows)}")
lines.append("")
lines.append("2) A-tier final")
if not a_tier:
    lines.append("- nenhum")
else:
    for i, c in enumerate(a_tier, 1):
        lines.append(
            f"- {i}. {c.get('nome_estabelecimento','?')} ({c.get('cidade','?')}) | "
            f"overall={c.get('overall_conf','?')} | linkedin={'sim' if c.get('decisor_linkedin_url') else 'não'} | "
            f"email={c.get('email_raw','não encontrado')}"
        )
lines.append("")
lines.append("3) Backups")
if not backup:
    lines.append("- nenhum")
else:
    for i, c in enumerate(backup, 1):
        lines.append(
            f"- {i}. {c.get('nome_estabelecimento','?')} ({c.get('cidade','?')}) | "
            f"overall={c.get('overall_conf','?')} | linkedin={'sim' if c.get('decisor_linkedin_url') else 'não'}"
        )
lines.append("")
lines.append("4) Arquivos")
lines.append(f"- CSV teste: {csv_path}")
lines.append(f"- Summary teste: {summary_path}")
with open(summary_path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")

print(f"CSV teste: {csv_path}")
print(f"Summary teste: {summary_path}")
PY
