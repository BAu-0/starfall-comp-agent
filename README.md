# Starfall Compensation Review Agent

An AI-agnostic, deterministic compensation review workflow built for the Scopely Compensation / Automation Partner Work Sample (fictional company: **Starfall Interactive**).

**Principle:** *Python calculates. The AI reviews and explains. People decide.*

## Quick Start

See [HOW_TO_RUN.md](HOW_TO_RUN.md) for complete setup and usage instructions across AI tools (Antigravity, Claude, ChatGPT, Gemini CLI, Codex) and storage modes (local folder or synced Google Drive folder).

To verify the local environment and input discovery without running an AI tool:

```bash
python skills/starfall-review/scripts/run_model.py --check
```

## Layout

- `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` — Agent identity, boundaries, and entry instructions
- `config/` — Storage paths (`paths.yaml`), candidate policies (`policies.yaml`), and operating controls (`controls.yaml`)
- `input/` — The six synthetic source files (read-only)
- `output/` — Run folders (`output/sample_run/` holds the committed baseline)
- `memory/` — Human decisions (`decisions.csv`) and run history (`run_history.csv`)
- `skills/starfall-review/` — Agent procedure (`SKILL.md`), CLI tools, and deterministic `starfall` Python package
- `tests/` — Automated verification suite and pristine source fixtures
- `docs/` — Runbook, safeguards, design decisions, test evidence, and AI-use log
