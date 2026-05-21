#!/bin/bash
# Cashtrack daily research — Phase A/B/C via pipeline.py (no LLM).
set -eu

PIPELINE="/data/.openclaw/workspace-cashtrack/cashtrack/scripts/pipeline.py"
SECRETS="/root/.openclaw/credentials"
DATE="${1:-$(TZ=America/Sao_Paulo date +%Y%m%d)}"

export SERPAPI_API_KEY="${SERPAPI_API_KEY:-$(python3 -c "
import json
for p in ('$SECRETS/serpapi-secrets.json', '$SECRETS/local-secrets.json'):
    try:
        k = json.load(open(p)).get('SERPAPI_API_KEY', '')
        if k and not k.startswith('ntn_'):
            print(k)
            break
    except Exception:
        pass
")}"

if [ -z "${SERPAPI_API_KEY:-}" ]; then
  echo "erro: SERPAPI_API_KEY ausente ou inválida"
  exit 1
fi

# BRAVE optional (Phase B/C enrichment)
if [ -z "${BRAVE_API_KEY:-}" ]; then
  export BRAVE_API_KEY="$(python3 -c "
import json
from pathlib import Path
for p in (
    Path('$SECRETS/local-secrets.json'),
    Path('/root/.openclaw/openclaw.json'),
):
    try:
        data = json.loads(p.read_text())
        k = data.get('BRAVE_API_KEY') or (data.get('env') or {}).get('BRAVE_API_KEY')
        if k:
            print(k)
            break
    except Exception:
        pass
" 2>/dev/null || true)"
fi

exec /usr/bin/python3 "$PIPELINE" --date "$DATE"
