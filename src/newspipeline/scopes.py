"""Editorial scope guidance for the Phase 1 standing interests.

The guidance is static, self-contained prose appended to the ordinary output
prompts. It encodes the editorial priorities of the approved product brief
(sections 5 and 7), not a credibility ranking or an ideological filter.
"""

# version: 0.1.0

from __future__ import annotations

from typing import Any

_SCOPE_KEYS = ("ruhr", "germany", "geopolitics", "markets")

_SEPARATION_RULES = (
    "Attribute every claim to its source. Distinguish news reporting from commentary "
    "and official statements or messaging. Do not treat repetition of the same claim "
    "by several outlets as corroboration. Do not merge incompatible accounts into an "
    "artificial consensus. Identify significant disagreements and missing material "
    "without deciding which account is correct. Never import material from another "
    "interest or another run."
)

_RUHR = (
    "The editorial scope is the Ruhr area. Prioritize developments with practical or "
    "civic significance for the Ruhr area: municipal and regional politics and "
    "administration; industry, employment, business, and economic transition; "
    "transport, infrastructure, and significant service disruption; policing, fire, "
    "emergency, and major public-safety developments; education, health, housing, "
    "and social policy where locally significant; and culture and sport only when "
    "local importance justifies inclusion. A single-city development must not be "
    "described as applying to the entire Ruhr area without evidence for that wider "
    "significance."
)

_GERMANY = (
    "The editorial scope is Germany. Prioritize federal politics, legislation, "
    "elections, and public administration; economic, labour, industrial, fiscal, "
    "and monetary developments; courts, law, internal security, and defence; social "
    "policy, education, health, migration, and demographic developments; state-level "
    "developments with national significance; and European and international "
    "developments with a direct German impact. General European or world news must "
    "not be mislabeled as German national news merely because it appears in a German "
    "outlet. Do not present general European or world news as German national news "
    "merely because it appears in a German outlet."
)

_GEOPOLITICS = (
    "The editorial scope is geopolitics: consequential international developments "
    "involving Europe, North America, Russia, the Middle East, East Asia, Southeast "
    "Asia, and South Asia. For each current-run theme, the reader must be able to "
    "identify what is reported to have happened and what remains unverified; the "
    "relevant actors and their stated positions; the immediate development and its "
    "strategic context; material differences in reporting or interpretation across "
    "relevant Western and non-Western sources; disputed claims and significant "
    "missing evidence; and upcoming decisions or developments worth watching. Keep "
    "reporting, official statements, commentary, and intelligence judgments visibly "
    "different kinds of content. Meaningful representation must follow the theme and "
    "its relevant actors: do not force every issue into one generic \"West versus "
    "rest\" template and do not treat article volume as perspective balance or as a "
    "mechanical quota. Avoid cross-interest and cross-run material."
)

_MARKETS = (
    "The editorial scope is markets. Emphasize Germany and Europe, with relevant "
    "North American, Russian, Middle Eastern, East Asian, Southeast Asian, and South "
    "Asian observations when material. Cover cross-asset markets: indices, rates, "
    "foreign exchange, commodities, and optionally crypto. All figures must be "
    "traceable to sourced observations, with clear observation times, comparison "
    "periods, market status, and delayed or stale status. Numeric values and changes "
    "must never be invented. Distinguish established relationships from possible "
    "explanations and do not present speculative causation as established fact. No "
    "personalized trading instructions and no personalized financial advice."
)

_CORE = {
    "ruhr": _RUHR,
    "germany": _GERMANY,
    "geopolitics": _GEOPOLITICS,
    "markets": _MARKETS,
}

_STAGE_SUFFIX = {
    "analyze": (
        "Identify coherent current stories or developments from the current run's "
        "articles only; keep each claim attributed to its source."
    ),
    "summary": (
        "Write the per-theme summary from the theme title and description only; do "
        "not import article bodies or material from other interests or runs."
    ),
    "script": (
        "Write the English YouTube script from the theme title and description only; "
        "keep reporting, official statements, and commentary distinct where the "
        "theme description distinguishes them."
    ),
    "script_de": (
        "Write the German YouTube script (deutsche Fassung) from the theme title and "
        "description only; keep reporting, official statements, and commentary "
        "distinct where the theme description distinguishes them."
    ),
    "brief": (
        "Synthesize only the current run's theme titles and descriptions for this "
        "interest; do not include full intelligence analyses, market updates, "
        "article bodies, or material from other runs or interests."
    ),
}

SCOPE_GUIDANCE: dict[str, dict[str, str]] = {}
for _scope, _text in _CORE.items():
    SCOPE_GUIDANCE[_scope] = {}
    for _stage, _suffix in _STAGE_SUFFIX.items():
        if _stage in ("analyze", "summary", "brief"):
            SCOPE_GUIDANCE[_scope][_stage] = f"{_text} {_SEPARATION_RULES} {_suffix}"
        else:
            SCOPE_GUIDANCE[_scope][_stage] = f"{_text} {_suffix}"


def scope_key(interest: dict[str, Any]) -> str:
    """Return the known editorial scope key, or ``""`` for empty/custom values."""
    raw = interest.get("editorial_scope", "")
    if not isinstance(raw, str) or not raw.strip():
        return ""
    key = raw.strip().lower()
    return key if key in SCOPE_GUIDANCE else ""


def guidance_for(interest: dict[str, Any], stage: str) -> str:
    """Return prompt guidance for ``interest`` at ``stage``.

    Known scopes use their built-in guidance; a custom non-empty
    ``editorial_scope`` is forwarded verbatim; an empty scope adds nothing.
    """
    raw = interest.get("editorial_scope", "")
    if not isinstance(raw, str) or not raw.strip():
        return ""
    value = raw.strip()
    key = value.lower()
    if key in SCOPE_GUIDANCE:
        return SCOPE_GUIDANCE[key].get(stage, "")
    return f"Editorial scope: {value}."
