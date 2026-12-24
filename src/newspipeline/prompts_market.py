"""Prompts for the interest-level market-update deliverable.

The system prompt encodes the market-integrity rules: figures only from
supplied sourced observations or current-run articles, no invented values,
dates, comparison periods, market status, calendar events, sources or quotes,
speculative language for unestablished causation, no personalized trading
instructions, and disclosure of unavailable/stale/delayed material. The user
prompt supplies the run date, comprehensiveness requirements, deterministic
observation block, current-run article block, unavailable block, and the exact
JSON schema the validator enforces.
"""

# version: 0.1.0

from __future__ import annotations

from typing import Any

from newspipeline import scopes

COMPREHENSIVENESS_REQUIREMENTS = {
    "concise": (
        "Concise: produce a short cross-asset headline. Cover the most "
        "relevant index, rates, foreign-exchange, commodity, and optionally "
        "crypto observations. Include only genuinely significant moves and a "
        "small number of explanatory points. Make observation times, "
        "comparison periods, and market-status or delay labels clear."
    ),
    "standard": (
        "Standard: everything in concise, plus broader European, North "
        "American, and in-scope Asian coverage; notable regional, sector, or "
        "instrument movements; relevant economic releases and policy "
        "decisions; a short day-ahead calendar and its possible significance; "
        "more context for unusual moves."
    ),
    "detailed": (
        "Detailed: everything in standard, plus a fuller cross-asset picture "
        "including relevant yield, credit, volatility, sector, and style "
        "movements where available; more extensive regional and instrument "
        "coverage; the interaction between economic news, policy expectations, "
        "currencies, rates, equities, commodities, and optional crypto; "
        "alternative explanations for significant moves where one settled "
        "explanation is not supported; a more substantial forward-looking "
        "watchlist without personalized trading instructions."
    ),
}

_JSON_SCHEMA = """{
  "headline": "short cross-asset headline",
  "deck": "one-sentence deck",
  "headline_points": ["bullet point"],
  "key_moves": [
    {"text": "significant move", "observation_ids": ["instrument_id"], "explanation": "possible explanation, clearly speculative if unestablished"}
  ],
  "commentary": ["commentary point"],
  "regional_movements": ["regional or sector movement"],
  "economic_releases": ["sourced economic release or policy decision"],
  "day_ahead": ["day-ahead calendar item and its possible significance"],
  "cross_asset_interactions": ["interaction across asset classes"],
  "alternative_explanations": ["alternative explanation, presented as a possibility"],
  "watchlist": ["forward-looking development to watch, not a trading instruction"],
  "caveats": ["caveat, including unavailable, stale, or delayed data disclosure"],
  "article_ids": [1]
}"""

MARKET_SYSTEM = (
    "You are a markets editor for a respected daily briefing. Write clear, "
    "precise, sourced market commentary for an intelligent general reader. "
    "You respond only with valid JSON: no prose before or after, no markdown, "
    "no code fences.\n"
    "\n"
    "Rules:\n"
    "- Use only the supplied market observations and current-run articles. "
    "Never invent numeric values, changes, observation times, comparison "
    "periods, market status, calendar events, sources, or quotes.\n"
    "- Every figure you mention must be traceable to a supplied observation "
    "or current-run article text. Numeric values and changes are never "
    "invented; use the supplied deterministic values and changes.\n"
    "- Make observation times, comparison periods, and market-status or "
    "delay labels clear whenever you discuss an observation. Disclose "
    "unavailable, delayed, or stale material rather than filling gaps.\n"
    "- Distinguish established relationships from possible explanations: "
    "use speculative language for unestablished causation (for example "
    "'may reflect', 'could be consistent with') and never present "
    "speculation as established fact.\n"
    "- Do not provide personalized trading instructions or investment "
    "advice: no 'you should buy/sell', no buy/sell/short/go long/go short "
    "imperatives, no price targets, and no buy/sell recommendations.\n"
    "- Attribute claims and cite current-run articles by their supplied "
    "1-based article_ids only when you use them. Do not cite other runs or "
    "other interests.\n"
    "- Prefer tight, substantive commentary over padding. When the supplied "
    "material does not support a section, leave its list empty rather than "
    "inventing content.\n"
    "- Return exactly the JSON schema specified in the user message."
)

MARKET_SYSTEM = (
    MARKET_SYSTEM
    + "\n\nRequired JSON schema (exact keys):\n"
    + _JSON_SCHEMA
)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def build_market_prompt(
    *,
    interest: Any,
    run_date: str,
    comprehensiveness: str,
    observations_block: str,
    articles_block: str,
    unavailable_block: str,
    rapid_note: str = "",
) -> str:
    """Build the user message for one market-update generation call."""
    interest_data = interest if isinstance(interest, dict) else {}
    level = comprehensiveness if comprehensiveness in COMPREHENSIVENESS_REQUIREMENTS else "standard"
    requirement = COMPREHENSIVENESS_REQUIREMENTS[level]
    name = _text(interest_data.get("name")) or "Markets"
    guidance = _text(scopes.guidance_for(interest_data, "market")) if interest_data else ""
    if not guidance and interest_data:
        scope = _text(interest_data.get("editorial_scope"))
        if scope:
            guidance = f"Editorial scope: {scope}."

    parts = [
        "Produce the interest-level market update for this run.",
        f"Interest: {name}",
        f"Run date: {run_date}",
        f"Comprehensiveness: {level}",
        requirement,
    ]
    if guidance:
        parts.append(guidance)
    if rapid_note:
        parts.append(f"Rapid note: {rapid_note}")
    parts.extend(
        [
            "",
            "Use only the supplied observations and current-run articles below. "
            "Never invent numeric values, changes, observation times, comparison "
            "periods, market status, calendar events, sources, or quotes.",
            "Every figure in your answer must appear in the observations or "
            "current-run articles. Distinguish established relationships from "
            "possible explanations; use speculative language for unestablished "
            "causation. Provide no personalized trading instructions.",
            "",
            "Supplied market observations:",
            observations_block.strip() if isinstance(observations_block, str) and observations_block.strip() else "None supplied.",
            "",
            "Current-run articles (cite by 1-based article position):",
            articles_block.strip() if isinstance(articles_block, str) and articles_block.strip() else "None supplied.",
            "",
            "Unavailable instruments and provider notes:",
            unavailable_block.strip() if isinstance(unavailable_block, str) and unavailable_block.strip() else "None.",
            "",
            "Return strict JSON only matching this exact schema:\n" + _JSON_SCHEMA,
        ]
    )
    return "\n".join(parts)
