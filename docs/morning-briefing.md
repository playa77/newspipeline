# Morning briefing — Phase 1 product-to-implementation guide

This guide maps the approved Morning Briefing product behavior (Phase 1) to
the newspipeline implementation. The product brief defines **what** the
expansion must do; all engineering choices it reserved (§13) are recorded in
[DECISIONS.md](../DECISIONS.md) as D26–D29 and guard invariants G11–G13.
Phase 2 (read-only X and YouTube ingestion) is explicitly deferred and is not
implemented here.

## 1. Product invariants preserved

The morning briefing is the recipient's set of independent interest runs and
their existing per-theme/per-interest outputs — it is **not** a new
recipient-wide email, shared article pool, or continuing analytical model.

- **Interests are durable configured scopes.** A run belongs to exactly one
  `(recipient_id, interest_name)` `interest_scopes` identity; recipient
  inheritance never merges interests into one editorial scope.
- **URLs dedupe within that scope.** A URL already retained by the same
  recipient/interest is skipped in later runs and is independently eligible in
  another interest or recipient.
- **Themes are run-local.** Analysis creates themes only from the current
  run's articles (`theme_articles` composite FKs enforce one run). A theme
  never continues, matches, or updates across runs; a similar later subject is
  a new theme with a new identity and new deliverables.
- **Per-theme outputs and the interest brief are distinct.** Summary and
  EN/DE script generation read only the theme's title/description; the daily
  brief synthesizes only the current run's theme titles/descriptions and never
  reads earlier runs or becomes a container for full analyses/market updates.
- **Delivery fans out from one run.** At most one interest-level brief email;
  optional separate per-theme emails with that theme's enabled deliverables;
  an optional separate Markets interest email when the market update is
  enabled; and a run-date Markdown archive. Suppressing per-theme emails does
  not suppress generation or archiving.
- **No invented content.** Empty article sets, stage failures, unavailable
  providers, stale observations and invalid model output are disclosed rather
  than filled in.

## 2. Four standing interests and editorial scopes

Phase 1 defines four independent standing interests in
`sources.build_standing_interests()`:

| Interest name | `editorial_scope` | Phase 1 defaults |
|---|---|---|
| `Ruhr area` | `ruhr` | catalog feeds with verified URLs, `delivery = ["file"]`, market update off, intelligence analysis off |
| `Germany` | `germany` | same |
| `Geopolitics` | `geopolitics` | same |
| `Markets` | `markets` | same, plus `enable_market_update = true`, `market_comprehensiveness = "standard"`, `market_instruments = DEFAULT_MARKET_INSTRUMENTS` |

`newspipeline seed-phase1` (opt-in) appends any standing interest whose name is
not already present, under the config mutation lock, and never overwrites an
existing interest or touches `.env`. Repeated runs print
`phase 1 interests already present` and leave the file byte-identical.
No Africa or Latin America scopes/source packs exist.

`editorial_scope` selects static prompt guidance from `scopes.SCOPE_GUIDANCE`:

- **Ruhr area:** municipal/regional politics and administration; industry,
  employment, business and economic transition; transport, infrastructure and
  significant disruption; policing/fire/emergency/public safety; education,
  health, housing and social policy where locally significant; culture and
  sport only when local importance justifies it. A single-city development
  must not be generalized to the whole Ruhr area without evidence.
- **Germany:** federal politics/legislation/elections/administration; economic,
  labour, industrial, fiscal and monetary developments; courts, law, internal
  security and defence; social policy, education, health, migration and
  demographics; state-level developments with national significance; European
  and international developments with direct German impact. General European
  or world news must not be mislabeled as German national news merely because
  a German outlet carries it.
- **Geopolitics:** consequential international developments across Europe,
  North America, Russia, the Middle East, East Asia, Southeast Asia and South
  Asia. Ordinary outputs must let the reader see what is reported vs
  unverified, relevant actors and stated positions, immediate development and
  strategic context, material Western/non-Western reporting differences,
  disputed claims and missing evidence, and upcoming decisions. Reporting,
  official statements, commentary and intelligence judgments remain distinct;
  no generic "West versus rest" template or article-volume balance.
- **Markets:** Germany/Europe emphasis with relevant North American, Russian,
  Middle Eastern, East Asian, Southeast Asian and South Asian observations;
  cross-asset indices, rates, FX, commodities and optional crypto; all figures
  traceable to sourced observations with times/comparison/status/delay labels;
  no speculative causation presented as fact and no personalized trading
  instructions.

The guidance is appended to analyze, summary, script, script_de and brief
prompts (`pipeline.py`), while analyze/brief also carry the approved §7.3
separation-of-collection rules in `prompts.py`. A non-empty custom
`editorial_scope` is forwarded as `Editorial scope: <value>.`; empty adds no
guidance. Balanced round-robin article sampling across feeds is unchanged.

## 3. Source catalog and metadata policy

`sources.py` holds the code-resident editorial catalog (`CATALOG`, 345
entries) covering the product brief §10.1–§10.12 groups:

- Scopes: `ruhr` (29 entries), `germany` (30), `geopolitics` (223), `markets`
  (86; entries named in §10.12 may carry additional scopes).
- Each `SourceEntry` records **factual context only**: `id`, `name`,
  `country`, `region`, `language`, `ownership`, `affiliation`, `status`,
  `content_type`, `syndication`, `scopes`, `feed_url` and `category`.
  Allowed `status` values: `official`, `state`, `public_service`,
  `commercial`, `independent`, `opposition`, `exile`, `specialist` (or empty);
  `content_type`: `news_reporting`, `wire_copy`, `commentary`,
  `official_statement`, `other` (or empty); `syndication`: `original`,
  `syndicated`, `mixed` (or empty). These labels describe the source/item and
  are **not** credibility scores or quality tiers.
- Only a verified subset exposes a `feed_url`; other entries keep
  `feed_url = ""` and cannot be enabled from the catalog API without
  supplying an explicit URL as a normal feed.
- `METADATA_FIELDS = (source_id, country, region, language, ownership,
  affiliation, status, content_type, syndication)`. Feed validation
  (`web/app.py::_validate_feed`) accepts `name`, `url`, `category` plus these
  fields, strips strings, validates the enumerated values and rejects unknown
  fields. Omitted metadata fields normalize to `""`.
- Metadata travels end-to-end: feed metadata is snapshotted into
  `articles.source_meta` JSON during scrape; analyze prompts render a
  `Source metadata:` line (or `unspecified`); theme/brief sources and
  intelligence evidence resolve the factual source type (`content_type`
  falling back to `status`) for attribution and the required analysis sources.

**Enablement routes** (all under the config mutation lock):

| Route | Behavior |
|---|---|
| `GET /api/source-catalog?scope=` | JSON `{"sources": [...]}`; optional scope must be `ruhr`, `germany`, `geopolitics` or `markets` (400 otherwise) |
| `POST /api/interests/<name>/sources` | Body `{"source_id": "..."}`; 404 unknown, 400 if the catalog entry has no feed URL, 409 if that URL is already enabled; adds catalog feed with metadata and returns 201 `{"feeds": [...]}` |
| `DELETE /api/interests/<name>/sources/<source_id>` | Removes the enabled feed matching `source_id`; 404 when absent |
| `POST /api/recipients/<rid>/interests/<name>/sources` | Recipient-scoped parity route; same validation/errors, saves a sparse `feeds` override |
| `DELETE /api/recipients/<rid>/interests/<name>/sources/<source_id>` | Recipient-scoped disable; same behavior |

**Phase gate:** X and YouTube are Phase 2 source types. No catalog entry uses
them (`sources.PHASE2_SOURCE_TYPES`), `is_phase1_metadata` rejects social
shapes, and feed endpoints return HTTP 400 with the exact message
`X and YouTube source ingestion is Phase 2 and not enabled` for
`source_kind`/`platform`/`source_type` values `x` or `youtube` (case-insensitive).
Existing English/German YouTube-script **output generation** remains available;
it is distinct from ingestion.

## 4. Market update deliverable (Markets interest)

Configuration keys (per interest; sparse-recipient compatible):

- `enable_market_update` — boolean, default `false`.
- `market_comprehensiveness` — `concise` | `standard` | `detailed`, default
  `standard`.
- `market_instruments` — list of unique instrument ids, max 50; empty list
  uses the built-in default set (`sources.DEFAULT_MARKET_INSTRUMENTS`: `dax`,
  `euro_stoxx_50`, `eur_usd`, `eur_gbp`, `eur_jpy`, `usd_rub`, `sp500`,
  `us_10y`, `brent`).

**Deterministic observations.** `market.py` collects sourced observations
from the European Central Bank euro reference-rate history (ECB), FRED
series, and Stooq daily closes through the shared politeness layer. The fixed
`INSTRUMENTS` catalog covers indices, rates, FX, commodities and optional
crypto across the required regions. Values, previous values, changes and
percentage/pp changes are computed with `decimal.Decimal` — never by a
language model. Every observation carries value, previous value, change,
comparison period, observation date, retrieval time, source name/URL, market
status, delayed/stale booleans and a delay label. Observations older than 4
days are marked stale; any observation older than the current UTC date is
delayed. Provider/parse/HTTP failures never raise: they become unavailable
entries plus notes that the document discloses. `select_observations` filters
for `concise` (primary instrument per asset class plus significant moves,
capped at 8, with an omission note), while `standard`/`detailed` keep all
configured observations; `detailed` adds deterministic derived spreads
(e.g. 10Y–2Y, Brent–WTI) when both legs exist.

**Generation and validation.** The pipeline stage order is scrape → analyze →
generate → intelligence → market → brief. The market stage runs only when
`enable_market_update` is true and at most once per run; an existing
`market_updates` row short-circuits regeneration. The prompt supplies run
date, level requirements, deterministic observation block, current-run
article block (1-based article positions), unavailable/notes block and the
exact JSON schema. `market_compose.validate_market_payload` rejects:
missing headline/deck, malformed list fields/key moves, unknown observation
ids, invalid/out-of-range article positions, any numeric or ISO-date token
not traceable to the selected observations or current-run article text, and
personalized trading instructions/price targets/buy-sell imperatives. Invalid
or missing model output (parse error, validation errors, LLM exception) is
never published: `fallback_document` produces a deterministic data-led
document with only sourced observations, disclosures and the reason
commentary was withheld. A provider outage still produces that disclosed
document.

**Separate delivery.** The result is stored in the dedicated `market_updates`
table (`UNIQUE(run_id)`, idempotent insert). With email delivery enabled it
is sent as its own `"<interest> Market Update — <run-date>"` email, even when
`email_themes` is false and independent of the brief. With file delivery it is
written as `market-update.md` in the run archive. It is never merged into the
daily brief or a per-theme email, and enabling/disabling it does not alter
brief content. The document contains observation bullets with all labels,
unavailable/stale disclosures, current-run reporting citations, level-specific
sections (regional/sector movements, economic releases, day-ahead for standard
and detailed; cross-asset interactions, alternative explanations and
watchlist for detailed), status/caveats, and sources.

## 5. One-time intelligence analysis

Configuration keys (independent per interest):

- `enable_intelligence_analysis` — boolean, default `false`.
- `intelligence_rapid_check` — boolean, default `false`; selects the
  abbreviated same-day prompt and labels the product exactly
  `Rapid assessment, unverified`.

**Semantics.** When enabled, each newly created run-local theme gets exactly
one structured `intelligence_analysis` deliverable. The pipeline skips a theme
that already has one, and `Store.insert_deliverable` is lock-protected
idempotent per `(theme_id, deliverable_type)`, so rendering or re-delivery
never regenerates an analysis. Disabled interests produce none and their
other outputs are unchanged. There is no standalone interest-level,
recipient-wide, or recurring intelligence product; a later similar subject is
a new theme and independently eligible.

**Evidence.** `intelligence.build_evidence(store, run_id, theme)` resolves
only the theme's `source_article_ids` through the current run's articles,
assigning ids `A1..An` with title, URL, publisher, date, source type, source
metadata and content (truncated to 2000 chars in the prompt). Cross-run and
cross-interest articles are excluded; social metadata is defensively ignored
(Phase 1 has none).

**Procedure and validation.** `prompts_intelligence.py` requests strict JSON;
`intelligence.validate_analysis` enforces the 12 required sections in order:

1. **Bottom line** — judgment, probability/narrow band or justified
   "No estimate", confidence separate from probability with basis.
2. **The question** — question, resolution criteria (or explanation),
   awareness, estimative/refusal flags, horizon.
3. **Key judgments** — 3–5, each with probability/band/justified refusal.
4. **Evidence base** — current-run evidence rows with reliability/access,
   supports/rules-out; strongest and thinnest identified.
5. **Competing hypotheses** — ACH with ≥3 mutually exclusive hypotheses
   including a null/no-change case and deception case (or written reason),
   C/I/NA matrix for every supplied evidence item, diagnosticity, ranking,
   rejection reasons retained, at least one non-diagnostic item.
6. **Assumptions** — S/C/U status, consequence if false, falsifier;
   unsupported assumptions become collection requirements or have a
   justification.
7. **Alternatives and scenarios** — drivers and four uniquely named scenarios
   (`mainline`, `downside`, `upside`, `frame_break`), a clearly separated
   nightmare, plus premortem causes with accepted/mitigated/rejected
   dispositions and reasons; non-estimative questions explain
   non-applicability instead.
8. **Indicators** — 5–9 dated (ISO), thresholded, sourced indicators and the
   scenarios they discriminate (not an automated watch system); explanation
   when not applicable.
9. **What would change this judgment** — dated observables.
10. **Gaps and collection requirements** — gap, state (`not_happening`,
    `unobservable`, `concealed`, `never_sought`) and where it could be sought.
11. **Confidence and caveats** — probability/confidence separated, limits,
    base rate/reference class and benchmark, honest chain multiplication.
12. **Sources** — resolved only from cited current-run evidence ids; model-
    supplied source lists are ignored, and every cited source carries date and
    type.

Validation also enforces refusal rules (cloud-like, unfalsifiable,
insider-concealed, or >5-year horizon questions may not receive point
estimates), justified "No estimate" wording, quotation/number/URL/evidence-id
traceability, cross-run isolation, and the rapid label behaviour. One repair
attempt appends validation errors and asks for corrected JSON; persistent
invalid output or LLM/internal failure stores an explicit failure-disclosure
document with all 12 sections and no fabricated content. A theme with no
current-run evidence stores an explicit no-estimate disclosure without an LLM
call. Both disclosures retain the rapid label when the rapid setting is on.

**Delivery boundaries.** The analysis is included in the theme's email when
separate per-theme emails are enabled (`email_themes = true`) and always
remains in that theme's archive report when file delivery is enabled
(`email_themes = false` suppresses analysis/theme emails but not archival).
It is never moved into the daily brief and no separate/consolidated
intelligence email exists.

## 6. Configuration, API and client reference

New interest defaults (in `recipients.INTEREST_DEFAULTS` and documented in
`config/settings.example.toml`): `editorial_scope = ""`,
`enable_market_update = false`, `market_comprehensiveness = "standard"`,
`market_instruments = []`, `enable_intelligence_analysis = false`,
`intelligence_rapid_check = false`. Existing configurations remain valid and
unchanged; omitted keys resolve through the existing sparse
shared-default/parent/recipient inheritance and can be reset with the
recipient `inherit` API.

Validation (`web/app.py::_validate_interest`, reused by recipient routes):
toggles must be booleans; `market_comprehensiveness` is one of
`concise|standard|detailed`; `market_instruments` is a list of unique stripped
non-empty strings, max 50 (duplicates rejected, not silently deduped);
`editorial_scope` is a stripped string of max 500 characters. Feed validation
is described in §3. No secret-setting endpoint, no new `.env` keys, and no new
dependencies were introduced.

**Paused state:** an interest is paused when `enabled = false` or when none of
`enable_summary`, `enable_script`, `enable_script_de`, `enable_brief`,
`enable_market_update` or `enable_intelligence_analysis` is enabled.

**Client:** the desktop Interests tab has a **Morning briefing** group with
`enable_market_update` ("Market update (separate Markets-level email/report)"),
a `market_comprehensiveness` combo (`concise`/`standard`/`detailed`), a
`market_instruments` comma-separated line edit (placeholder lists example ids),
`enable_intelligence_analysis` ("One-time intelligence analysis for each new
theme"), `intelligence_rapid_check` ("Use abbreviated same-day check (labels
'Rapid assessment, unverified')") and an `editorial_scope` line edit. The
controls enable/disable with the editor, show defaults for older interests,
round-trip the six keys in changed-only sparse saves, and contribute to the
paused notice. The advanced complete-configuration JSON editor also accepts
the new validated fields. See [client/README.md](../client/README.md).

**CLI:** `newspipeline seed-phase1` appends missing standing interests;
`newspipeline run` and `serve` are otherwise unchanged. Scheduled-delivery
snapshots retain the new non-secret keys
(`enable_market_update`, `market_comprehensiveness`, `market_instruments`,
`enable_intelligence_analysis`, `intelligence_rapid_check`, `editorial_scope`).

## 7. Implementation map, schema and tests

| Area | Implementation | Persistence / output |
|---|---|---|
| Catalog, metadata, standing interests | `src/newspipeline/sources.py` | feed dicts in `settings.toml`; `articles.source_meta` JSON |
| Editorial scope guidance | `src/newspipeline/scopes.py`, `prompts.py`, `pipeline.py` | prompt-only; no schema change |
| Source APIs | `web/app.py`, `web/recipient_api.py`, `cli.py` | config writes under mutation lock |
| Market observations/selection | `src/newspipeline/market.py` | in-memory `Observation`/`CollectionResult` |
| Market prompt/validation/composition | `prompts_market.py`, `market_compose.py`, `pipeline.py::_market` | `market_updates` table; email + `market-update.md` |
| Intelligence prompt/validation/composition | `prompts_intelligence.py`, `src/newspipeline/intelligence.py`, `pipeline.py::_intelligence` | `deliverables` row type `intelligence_analysis`; theme email/report |
| Delivery integration | `delivery.py`, `emailer.py`, `fileout.py`, `compose.py` | archive files and email recipients |
| Settings/validation/client | `recipients.py`, `scheduler.py`, `web/app.py`, client `widgets/interests_tab.py` | `settings.toml` |

Schema changes are additive: `articles.source_meta` nullable column
(`Store._ensure_columns` adds it to existing databases) and the `market_updates`
table (`run_id` unique FK, document content, word count). Existing tables,
ids and content are preserved.

Guard invariants added for this expansion (details and exact tests in
DECISIONS.md):

- **G11** market integrity and separation — `tests/test_market_update.py`,
  `tests/test_morning_briefing_e2e.py`.
- **G12** intelligence analysis one-time run-local compliance —
  `tests/test_intelligence_analysis.py`, `tests/test_morning_briefing_e2e.py`.
- **G13** Phase 1 source neutrality and phase gate — `tests/test_sources.py`,
  `tests/test_source_metadata.py`, `tests/test_api_morning_options.py`,
  `tests/test_phase1_standing_interests.py`, `tests/test_morning_briefing_e2e.py`.

Auxiliary suites cover editorial scope forwarding (`test_editorial_scopes.py`),
morning-option validation/recipient sparse controls
(`test_api_morning_options.py`), metadata persistence and migration
(`test_source_metadata.py`) and client controls
(`client/tests/test_morning_briefing_controls.py`). All existing G1–G10
guards remain green and unchanged.

## 8. Phase gate and deferred Phase 2

Phase 1 intentionally contains **no X or YouTube ingestion/monitoring**, no
automatic publishing, no recipient-wide consolidated email, no continuing
cross-run themes, no recurring intelligence assessments, no standing
watch-question machinery, no automatic indicator monitoring/world model, and
no Africa/Latin America coverage/source packs. The four standing interests,
catalog schema and feed validation enforce these boundaries. Phase 2 X/YouTube
source integration begins only after explicit approval of the Phase 1
prototype and is not unlocked by code completion or time alone.
