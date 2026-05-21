# Cashtrack Sales Skill

OpenClaw skill and deterministic lead pipeline for [Cashtrack](https://cashtrack.com.br) daily prospecting.

## Contents

| Path | Purpose |
|------|---------|
| `skills/cashtrack-sales/SKILL.md` | Agent instructions (scoring, CSV, 18-section summary) |
| `skills/cashtrack-sales/references/` | Product, ICP, objections, email templates |
| `scripts/pipeline.py` | Phase A/B/C runner (Maps + Brave enrichment) |
| `scripts/cashtrack-daily-research.sh` | Cron wrapper (loads API keys, runs pipeline) |
| `scripts/generate_summary.py` | Optional summary helper |
| `scripts/clear_state.sh` | Reset rotation / state files |

## Phase A volume

**2 core** Google Maps searches per run (`CORE_PER_RUN=2`, no exploratory). Rotation advances through `CORE_POOL` in `pipeline.py`.

## Install (OpenClaw workspace)

```bash
cp -r skills/cashtrack-sales /path/to/workspace/skills/
# Pipeline lives in workspace-cashtrack/cashtrack/scripts/ in production;
# copy scripts/pipeline.py to your cashtrack scripts dir or adjust paths in pipeline.py BASE.
```

## Requirements

- `python3`, SerpAPI key (`SERPAPI_API_KEY`)
- Optional: Brave Search key (`BRAVE_API_KEY`) for Phase B/C

## License

Private / workspace use unless otherwise noted.
