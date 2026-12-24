# AGENTS.md — newspipeline

Headless news-pipeline **server** (`src/newspipeline/`, dist `newspipeline`)
plus desktop **client** GUI (`client/src/newspipeline_client/`, dist
`newspipeline-client`) — two separate setuptools distributions in one repo,
each with its own `pyproject.toml` (add dependencies to the right one).
Python 3.12+, src layout. No linter/formatter/typechecker configured;
`pytest` is the only automated gate.

## Commands

```bash
source .venv/bin/activate
pip install -e ".[dev]"        # server + dev deps (client: pip install ./client)
pytest tests/ -v               # full suite — green and fully hermetic (~2.7 min, 309 tests)
pytest tests/test_rename_history.py -v   # single guard file
QT_QPA_PLATFORM=offscreen pytest client/tests/ -v  # desktop/API checks (14 tests; client and server installed)
```

App entry point (`newspipeline.cli`):
- `newspipeline run --interest NAME` / `run --all` — one-shot; exit 1 on any failure
- `newspipeline serve` — JSON API on 127.0.0.1:8421 + scheduler thread (`--no-scheduler` for API only)
- `newspipeline seed-phase1` — append the four Phase 1 standing interests (Ruhr area, Germany, Geopolitics, Markets) to settings.toml; never overwrites existing interests

## Architecture notes

- Pipeline stages in `pipeline.py`: scrape → analyze → generate → intelligence → market → brief.
  Run rows + articles live in SQLite (`data/news.db`); configuration lives
  in `config/settings.toml` (reference: `config/settings.example.toml`).
- Phase 1 morning briefing (`sources.py`, `scopes.py`, `market.py`, `market_compose.py`,
  `intelligence.py`, `prompts_market.py`, `prompts_intelligence.py`):
  - Four standing interests carry `editorial_scope` guidance (`ruhr`, `germany`,
    `geopolitics`, `markets`, or a custom label) forwarded to the prompts.
    `sources.py` holds the neutral, factual source catalog (no credibility
    ranking; no Africa/Latin America scopes) and builds the standing interests.
    Feed metadata (`source_id`, `country`, `region`, `language`, `ownership`,
    `affiliation`, `status`, `content_type`, `syndication`) is validated by the
    API, persisted on `articles.source_meta`, and rendered with sources.
    `GET /api/source-catalog` lists catalog entries; `POST/DELETE
    /api/interests/<name>/sources` (and recipient parity routes) enable/disable
    catalog feeds. X and YouTube source ingestion is Phase 2 and rejected in
    Phase 1.
  - Market update is a separate interest-level deliverable controlled by
    `enable_market_update`, `market_comprehensiveness` (concise | standard |
    detailed) and `market_instruments`. Observations come from deterministic
    ECB, FRED and Stooq parsers with Decimal-computed changes, observation
    time, comparison period, market status and delayed/stale labels. Model
    commentary is rejected and replaced with a deterministic data-led fallback
    when it contains untraceable numbers or trading instructions; provider
    failures/stale data are disclosed. One idempotent `market_updates` row per
    run; separate interest-level email and `market-update.md`, never merged
    into the brief or per-theme emails.
  - Intelligence analysis is optional per interest (`enable_intelligence_analysis`,
    `intelligence_rapid_check`), generated exactly once per newly created
    run-local theme record as an idempotent `intelligence_analysis` deliverable.
    The validator enforces the 12 required sections, ACH/diagnosticity,
    assumption/premortem/scenario/indicator rules, refusal-shaped questions
    (no manufactured point estimates), current-run evidence only, and resolved
    evidence sources; invalid output gets one repair attempt then an explicit
    non-fabricated failure/no-evidence document. Analysis appears only in the
    theme email/archive report (never as a separate or brief-embedded product);
    rapid mode is labelled `Rapid assessment, unverified`.
  - New interest keys and defaults live in `recipients.INTEREST_DEFAULTS` and
    inherit sparsely through recipients; an interest is paused when disabled or
    all of summary/script/script_de/brief/market update/intelligence analysis
    are off. `articles.source_meta` and the `market_updates` table are additive
    migrations. No new secrets or secret-setting endpoints were added.
- `serve` runs the scheduler on a background asyncio thread; settings are
  re-read every tick, so config edits apply without restart.
- Runs link to stable `interest_scopes` identified by `(recipient_id, interest_name)`;
  legacy interests use the empty recipient id. URLs dedupe within that scope.
  `theme_articles` composite FKs require theme/source membership within one run.
  Recipients inherit sparse shared/default/parent settings (recipients.py).
  Renaming goes exclusively through
  `POST /api/interests/<name>/rename` or its `/api/recipients/<id>/interests/`
  equivalent: rename the stable scope in SQLite first
  (idempotent), then atomically rewrite settings.toml; re-running a
  half-applied rename converges. `PUT /api/interests/<name>` can never
  change the name.
- Per-interest `delivery_schedule` is separate from collection `start_time`/
  `interval_hours`. Completed scheduled output is persisted in
  `pending_deliveries`; serve drains due jobs without needing an LLM key.
  Failed jobs require explicit retries; interrupted sends are at-least-once.
  See docs/recipients.md for API contracts and inheritance precedence.
- Orphaned `running` rows are swept to failed at **serve startup only**;
  one-shot `run` deliberately never sweeps (a concurrent serve may own the row).
- `NEWSPIPELINE_HOME=/dir` relocates `config/`, `data/`, `.env`,
  `output/`; it must be set for every process that touches state.

## Testing

- Fully hermetic via `tests/conftest.py`: fixture RSS feed + article pages +
  mock OpenAI-compatible `/v1/chat/completions` endpoint (`fixture_server`),
  fake SMTP server (`smtp_server`), and `isolated_config` redirecting
  settings/.env paths to tmp. Real `config/settings.toml`, `.env`, and
  `data/news.db` are never touched — keep it that way; use these fixtures.
- Guard tests G1–G13 are defined in DECISIONS.md and map 1:1 to named files
  (`test_secrets`, `test_store`, `test_scheduler`, `test_pipeline`,
  `test_e2e`, `test_scrape_loop`, `test_emailer_tls`,
  `test_rename_history`, `test_startup_sweep`, `test_llm_null_content`;
  G11 market integrity/separation: `test_market_update` + `test_morning_briefing_e2e`;
  G12 one-time run-local intelligence compliance: `test_intelligence_analysis` +
  `test_morning_briefing_e2e`; G13 source neutrality and phase gate:
  `test_sources` + `test_source_metadata`/`test_api_morning_options`/
  `test_phase1_standing_interests`). Never weaken or skip them.
- The client has HTTP-routing/offscreen regression tests in `client/tests/`,
  including complete-configuration editor integration with the server API and
  the Morning briefing controls (`test_morning_briefing_controls`).
  Install both distributions to run these checks. Visual desktop and remote
  SSH checks remain manual (client/README.md checklist).
- Current measured suite: 309 server tests + 14 offscreen client tests.

## Hard boundaries

- Secrets (`NEWS_API_KEY`, `NEWS_SMTP_PASSWORD`) live only in `.env` — never
  in settings.toml, logs, or any API response (G1). There is deliberately NO
  secret-setting API endpoint; `.env` is edited over SSH. Phase 1 added no new
  secrets or secret-setting surface.
- Security model = SSH local forward + loopback-only bind, no TLS, no
  tokens. Do not "harden" it by exposing the API; the Host/Origin gates are
  defense-in-depth only.
- Authenticated SMTP must upgrade with a certificate-verifying TLS context
  before credentials (G7); self-signed/mismatched relays fail loudly by design.
- Config/state writes go through tmp-file + `os.replace` under the mutation
  lock; never write settings.toml directly.
- Phase 1 excludes X and YouTube ingestion/monitoring and Africa/Latin America
  dedicated interests or source packs; do not add those without a Phase 2
  product decision.

## Conventions

- Source files carry a trailing `# version:` comment; bump it when editing a file.
- Process docs are part of the workflow: append decisions to `DECISIONS.md`
  as they are made (R1/R2/R3 tagged), append changes to `CHANGELOG.md`,
  update `README.md` when behavior changes, and keep `DEPLOYMENT.md` current
  (the live install runs on this host under the existing `devops` account,
  D21 — no dedicated service user, and password auth stays enabled).
