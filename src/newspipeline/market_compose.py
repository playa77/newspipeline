"""Validation and document composition for the market-update deliverable.

Model prose is accepted only when every numeric/date token is traceable to a
selected sourced observation or a current-run article and no personalized
trading instruction appears. Invalid or missing model output is replaced by a
deterministic data-led fallback document; invalid model text is never
published.
"""

# version: 0.1.2

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Iterator

from newspipeline import compose, market
from newspipeline.document import Bullets, Document, Paragraph, Section, Source

MARKET_NOTE = (
    "Market observations are sourced and timestamped; delayed/stale labels "
    "indicate data freshness."
)
NO_REPORTING_NOTE = "No current-run reporting sources were cited."
FALLBACK_NOTE = (
    "No sourced commentary was published; model commentary was withheld."
)
DELAY_NOTE = (
    "Observation times, comparison periods, market-status labels, and delay "
    "labels describe data freshness; end-of-day and reference-rate "
    "observations are not real-time."
)
NO_UNAVAILABLE_NOTE = (
    "No unavailable or stale observations were reported for this update."
)
NO_SIGNIFICANT_MOVES = (
    "No significant moves were identified in the selected observations."
)
ALT_EXPLANATION_NOTE = (
    "Unconfirmed explanations below are possibilities, not established facts."
)

_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER_RE = re.compile(r"(?<![\w.])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")

_SHORT_VERB = (
    r"short(?!\s+(?:end|side|covering|term|dated|squeeze|interest|"
    r"position|selling)s?(?![-A-Za-z0-9_]))"
)
_BUY_SELL = r"(?:buy|sell)(?![\s-]+side(?![-A-Za-z0-9_]))"
_ACTION_VERBS = (
    r"(?:buying(?!\s+pressure(?![-A-Za-z0-9_]))|"
    r"selling(?!\s+pressure(?![-A-Za-z0-9_]))|"
    r"shorting|going\s+long|going\s+short|"
    + _BUY_SELL + r"|go\s+long|go\s+short|" + _SHORT_VERB + r")"
)
_IMPERATIVE_VERBS = (
    r"(?:" + _BUY_SELL + r"|go\s+long|go\s+short|" + _SHORT_VERB + r")"
)

_TRADING_PATTERNS = (
    re.compile(
        r"\byou\s+(?:should|must|need\s+to|ought\s+to|can|may\s+want\s+to)\s+"
        r"\b" + _IMPERATIVE_VERBS + r"(?![-A-Za-z0-9_])",
        re.IGNORECASE,
    ),
    re.compile(
        r"\brecommend(?:s|ed|ing)?\s+(?:that\s+)?(?:[\w'-]+\s+){0,4}"
        r"\b" + _ACTION_VERBS + r"(?![-A-Za-z0-9_])",
        re.IGNORECASE,
    ),
    re.compile(r"\bprice\s+target\b", re.IGNORECASE),
    re.compile(
        r"(?:^|[.!?:;]\s+)" + _IMPERATIVE_VERBS + r"(?![-A-Za-z0-9_])",
        re.IGNORECASE,
    ),
    re.compile(
        _IMPERATIVE_VERBS + r"\s+"
        r"(?:now|today|immediately|at\s+these\s+levels)(?![-A-Za-z0-9_])",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:suggest(?:s|ed|ing)?|advis(?:e|es|ed|able|ing)|consider|"
        r"considering|entry\s+(?:point|level)(?!\s+for(?![-A-Za-z0-9_])))\b"
        r"[^.!?]{0,60}"
        r"\b" + _ACTION_VERBS + r"(?![-A-Za-z0-9_])",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bshould\s+\b" + _IMPERATIVE_VERBS + r"(?![-A-Za-z0-9_])",
        re.IGNORECASE,
    ),
)

_STRING_LIST_KEYS = (
    "headline_points",
    "commentary",
    "regional_movements",
    "economic_releases",
    "day_ahead",
    "cross_asset_interactions",
    "alternative_explanations",
    "watchlist",
    "caveats",
)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _obs_get(observation: Any, field: str, default: Any = "") -> Any:
    if isinstance(observation, dict):
        return observation.get(field, default)
    return getattr(observation, field, default)


def _allowed_corpus(
    observations: list[Any], articles: list[dict[str, Any]]
) -> tuple[set[Decimal], set[str]]:
    allowed_numbers: set[Decimal] = set()
    allowed_dates: set[str] = set()
    texts: list[str] = []
    observation_fields = (
        "instrument_id", "label", "asset_class", "region", "unit", "value",
        "previous_value", "change", "change_percent", "comparison_period",
        "observed_at", "retrieved_at", "source_name", "source_url",
        "market_status", "delay_label",
    )
    for observation in observations or []:
        for field in observation_fields:
            value = _obs_get(observation, field, "")
            if isinstance(value, str) and value.strip():
                texts.append(value)
    for article in articles or []:
        if not isinstance(article, dict):
            continue
        for field in ("title", "excerpt", "content", "url", "feed_name", "published_at"):
            value = article.get(field)
            if isinstance(value, str) and value.strip():
                texts.append(value)
    for text in texts:
        for match in _ISO_DATE_RE.finditer(text):
            allowed_dates.add(match.group(0))
        working = _ISO_DATE_RE.sub(
            lambda m: " " + m.group(0).replace("-", " ") + " ", text
        )
        for match in _NUMBER_RE.finditer(working):
            token = match.group(0)
            try:
                allowed_numbers.add(Decimal(token.replace(",", "").replace("+", "")))
            except InvalidOperation:
                continue
    return allowed_numbers, allowed_dates


def _iter_strings(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
        return
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            yield from _iter_strings(child, child_path)
        return
    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            yield from _iter_strings(child, f"{path}[{index}]")


def validate_market_payload(
    payload: Any,
    observations: list[Any],
    articles: list[dict[str, Any]],
    selected_ids: list[Any] | None,
) -> list[str]:
    """Return every validation error for a market-update payload."""
    if not isinstance(payload, dict):
        return ["payload must be a JSON object"]
    errors: list[str] = []
    observation_list = list(observations or [])
    article_list = list(articles or [])

    if selected_ids is None:
        selected_set = {
            str(_obs_get(observation, "instrument_id", ""))
            for observation in observation_list
        }
    else:
        selected_set = set()
        for item in selected_ids:
            if isinstance(item, str):
                selected_set.add(item)
            elif hasattr(item, "instrument_id"):
                selected_set.add(str(item.instrument_id))

    for key in ("headline", "deck"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{key}: must be a non-empty string")

    for key in _STRING_LIST_KEYS:
        if key not in payload or payload.get(key) is None:
            continue
        value = payload.get(key)
        if not isinstance(value, list):
            errors.append(f"{key}: must be a list of strings")
            continue
        for index, item in enumerate(value):
            if not isinstance(item, str):
                errors.append(f"{key}[{index}]: must be a string")

    if "key_moves" in payload and payload.get("key_moves") is not None:
        moves = payload.get("key_moves")
        if not isinstance(moves, list):
            errors.append("key_moves: must be a list of objects")
        else:
            for index, item in enumerate(moves):
                if not isinstance(item, dict):
                    errors.append(f"key_moves[{index}]: must be an object")
                    continue
                text = item.get("text")
                if not isinstance(text, str) or not text.strip():
                    errors.append(f"key_moves[{index}].text: must be a non-empty string")
                if "explanation" in item and item.get("explanation") is not None:
                    if not isinstance(item.get("explanation"), str):
                        errors.append(
                            f"key_moves[{index}].explanation: must be a string"
                        )
                obs_ids = item.get("observation_ids", [])
                if obs_ids is None:
                    obs_ids = []
                if not isinstance(obs_ids, list):
                    errors.append(
                        f"key_moves[{index}].observation_ids: must be a list"
                    )
                else:
                    for obs_index, observation_id in enumerate(obs_ids):
                        if not isinstance(observation_id, str):
                            errors.append(
                                f"key_moves[{index}].observation_ids[{obs_index}]: "
                                "must be a string"
                            )
                        elif observation_id not in selected_set:
                            errors.append(
                                f"key_moves[{index}].observation_ids[{obs_index}]: "
                                f"unknown observation id {observation_id!r}"
                            )

    if "article_ids" in payload and payload.get("article_ids") is not None:
        article_ids = payload.get("article_ids")
        if not isinstance(article_ids, list):
            errors.append("article_ids: must be a list of 1-based article positions")
        else:
            for index, article_id in enumerate(article_ids):
                if isinstance(article_id, bool) or not isinstance(article_id, int):
                    errors.append(
                        f"article_ids[{index}]: must be a 1-based current-run "
                        "article position"
                    )
                elif not 1 <= article_id <= len(article_list):
                    errors.append(
                        f"article_ids[{index}]: unknown current-run article "
                        f"position {article_id}"
                    )

    allowed_numbers, allowed_dates = _allowed_corpus(observation_list, article_list)
    for field_path, text in _iter_strings(payload):
        field = field_path or "payload"
        for pattern in _TRADING_PATTERNS:
            if pattern.search(text):
                errors.append(
                    f"{field}: personalized trading instruction is not allowed"
                )
                break
        working = text
        for match in _ISO_DATE_RE.finditer(text):
            token = match.group(0)
            if token not in allowed_dates:
                errors.append(
                    f"{field}: date token {token!r} is not traceable to "
                    "observations or current-run articles"
                )
        working = _ISO_DATE_RE.sub(" ", working)
        for match in _NUMBER_RE.finditer(working):
            token = match.group(0)
            try:
                value = Decimal(token.replace(",", "").replace("+", ""))
            except InvalidOperation:
                errors.append(f"{field}: numeric token {token!r} is not traceable")
                continue
            if value not in allowed_numbers:
                errors.append(
                    f"{field}: numeric token {token!r} is not traceable to "
                    "observations or current-run articles"
                )
    return errors


def validation_failure_reason(errors: list[str]) -> str:
    """A digit-free reason suitable for a fallback document deck."""
    joined = " ".join(str(error).lower() for error in (errors or []))
    if any(
        token in joined
        for token in ("numeric", "not traceable", "date token")
    ):
        return (
            "model output contained figures not traceable to sourced "
            "observations or current-run articles"
        )
    if "trading instruction" in joined:
        return "model output contained a personalized trading instruction"
    if "article" in joined:
        return "model output cited an unknown current-run article"
    if "observation" in joined:
        return "model output cited an unknown selected observation"
    if "headline" in joined or "deck" in joined:
        return "model output was missing a required headline or deck"
    return "model output failed market validation"


# ---- document composition ----------------------------------------------------


def _format_value_unit(value: str, unit: str) -> str:
    if not value:
        return "value unavailable"
    if unit in ("%", "pp"):
        return f"{value}{unit}"
    return f"{value} {unit}".strip()


def _observation_bullet(observation: Any) -> str:
    label = _text(_obs_get(observation, "label", ""))
    instrument_id = _text(_obs_get(observation, "instrument_id", ""))
    asset_class = _text(_obs_get(observation, "asset_class", ""))
    region = _text(_obs_get(observation, "region", ""))
    unit = _text(_obs_get(observation, "unit", ""))
    value = _text(_obs_get(observation, "value", ""))
    previous = _text(_obs_get(observation, "previous_value", ""))
    change = _text(_obs_get(observation, "change", ""))
    change_percent = _text(_obs_get(observation, "change_percent", ""))
    comparison = _text(_obs_get(observation, "comparison_period", ""))
    observed_at = _text(_obs_get(observation, "observed_at", ""))
    market_status = _text(_obs_get(observation, "market_status", ""))
    delay_label = _text(_obs_get(observation, "delay_label", ""))
    source_name = _text(_obs_get(observation, "source_name", ""))
    source_url = _text(_obs_get(observation, "source_url", ""))

    parts = [
        f"{label} [{instrument_id}] ({asset_class}, {region})",
        f"value {_format_value_unit(value, unit)}",
    ]
    if previous:
        parts.append(f"previous value {previous}")
    if change:
        change_text = f"change {change}"
        if change_percent:
            change_text += f" ({change_percent})"
    else:
        change_text = "change unavailable"
    parts.append(change_text)
    parts.append(f"comparison {comparison or 'unavailable'}")
    parts.append(f"observed {observed_at or 'unavailable'}")
    parts.append(f"market status: {market_status or 'unavailable'}")
    parts.append(f"delay: {delay_label or 'unavailable'}")
    if source_url:
        parts.append(f"source {source_name} ({source_url})")
    else:
        parts.append(f"source {source_name or 'unavailable'}")
    return "; ".join(parts) + "."


def _observation_sources(observations: list[Any]) -> tuple[Source, ...]:
    sources: list[Source] = []
    for observation in observations or []:
        label = _text(_obs_get(observation, "label", ""))
        url = _text(_obs_get(observation, "source_url", ""))
        if not label and not url:
            continue
        sources.append(
            Source(
                title=f"{label or _text(_obs_get(observation, 'instrument_id', ''))} observation",
                url=url,
                publisher=_text(_obs_get(observation, "source_name", "")),
                date=_text(_obs_get(observation, "observed_at", ""))[:10],
                source_type="market_observation",
            )
        )
    return tuple(sources)


def _observations_section(
    observations: list[Any], comprehensiveness: str
) -> Section:
    bullets = [_observation_bullet(observation) for observation in observations or []]
    blocks: list[Any] = []
    if bullets:
        if comprehensiveness == "detailed":
            bullets.extend(market.derived_extras(observations))
        blocks.append(Bullets(tuple(bullets)))
    else:
        blocks.append(
            Paragraph("No market observations were available from the selected providers.")
        )
    return Section(
        heading="Market observations",
        blocks=tuple(blocks),
        sources=_observation_sources(observations),
    )


def _availability_section(
    observations: list[Any], unavailable: list[dict[str, Any]]
) -> Section | None:
    entries: list[str] = []
    for item in unavailable or []:
        if not isinstance(item, dict):
            continue
        label = _text(item.get("label")) or _text(item.get("instrument_id")) or "Unknown instrument"
        instrument_id = _text(item.get("instrument_id"))
        reason = _text(item.get("reason")) or "unavailable"
        suffix = f" ({instrument_id})" if instrument_id and instrument_id != label else ""
        entries.append(f"{label}{suffix}: unavailable — {reason}")
    for observation in observations or []:
        if bool(_obs_get(observation, "stale", False)):
            label = _text(_obs_get(observation, "label", "")) or _text(
                _obs_get(observation, "instrument_id", "")
            )
            instrument_id = _text(_obs_get(observation, "instrument_id", ""))
            observed_at = _text(_obs_get(observation, "observed_at", ""))
            delay_label = _text(_obs_get(observation, "delay_label", ""))
            entries.append(
                f"{label} ({instrument_id}): stale observation from "
                f"{observed_at} — {delay_label}"
            )
    if not entries:
        return None
    return Section(
        heading="Unavailable or stale observations",
        blocks=(Bullets(tuple(entries)),),
    )


class _ArticleStore:
    """Minimal read adapter so compose.resolve_sources can resolve positions."""

    def __init__(self, articles: list[dict[str, Any]]) -> None:
        self._articles = list(articles or [])

    def get_articles_by_ids(self, run_id: int, article_ids: list[int]) -> list[dict[str, Any]]:
        resolved: list[dict[str, Any]] = []
        for article_id in article_ids:
            if 1 <= article_id <= len(self._articles):
                resolved.append(self._articles[article_id - 1])
        return resolved


def _reporting_section(
    articles: list[dict[str, Any]], article_ids: list[int]
) -> Section | None:
    ids = list(dict.fromkeys(article_ids))
    if not ids:
        return None
    lines: list[str] = []
    for article_id in ids:
        if not 1 <= article_id <= len(articles):
            continue
        article = articles[article_id - 1]
        title = _text(article.get("title")) or _text(article.get("url")) or "Untitled"
        publisher = _text(article.get("feed_name"))
        published = _text(article.get("published_at"))[:10]
        url = _text(article.get("url"))
        details = ", ".join(part for part in (publisher, published) if part)
        line = f"[{article_id}] {title}"
        if details:
            line += f" — {details}"
        if url:
            line += f" — {url}"
        lines.append(line)
    if not lines:
        return None
    resolved = compose.resolve_sources(_ArticleStore(articles), 0, ids)
    return Section(
        heading="Current-run reporting",
        blocks=(Bullets(tuple(lines)),),
        sources=resolved,
    )


def _simple_section(heading: str, items: list[str], missing_label: str) -> Section:
    if items:
        blocks: tuple[Any, ...] = (Bullets(tuple(items)),)
    else:
        blocks = (
            Paragraph(
                f"No sourced {missing_label} was available in the current run."
            ),
        )
    return Section(heading=heading, blocks=blocks)


def _alternative_section(items: list[str]) -> Section:
    blocks: list[Any] = [Paragraph(ALT_EXPLANATION_NOTE)]
    if items:
        blocks.append(Bullets(tuple(items)))
    else:
        blocks.append(
            Paragraph(
                "No sourced alternative explanation analysis was available "
                "in the current run."
            )
        )
    return Section(heading="Alternative explanations", blocks=tuple(blocks))


def _status_section(
    *,
    caveats: list[str],
    provided_notes: list[str],
    unavailable: list[dict[str, Any]],
    observations: list[Any],
    cited_articles: bool,
    extra_paragraphs: list[str] | tuple[str, ...] = (),
) -> Section:
    blocks: list[Any] = []
    if caveats:
        blocks.append(Bullets(tuple(caveats)))
    has_stale = any(bool(_obs_get(obs, "stale", False)) for obs in observations or [])
    if not unavailable and not has_stale and not provided_notes:
        blocks.append(Paragraph(NO_UNAVAILABLE_NOTE))
    for paragraph in extra_paragraphs:
        if paragraph:
            blocks.append(Paragraph(paragraph))
    blocks.append(Paragraph(DELAY_NOTE))
    if provided_notes:
        blocks.append(Bullets(tuple(provided_notes)))
    article_note = (
        "Current-run reporting sources are cited in the Current-run reporting section."
        if cited_articles
        else NO_REPORTING_NOTE
    )
    blocks.append(Paragraph(article_note))
    return Section(heading="Status and caveats", blocks=tuple(blocks))


def _document_notes(
    provided_notes: list[str],
    *,
    cited_articles: bool,
    fallback: bool = False,
) -> tuple[str, ...]:
    notes = [MARKET_NOTE]
    for note in provided_notes or []:
        text = _text(note)
        if text and text not in notes:
            notes.append(text)
    if not cited_articles:
        if NO_REPORTING_NOTE not in notes:
            notes.append(NO_REPORTING_NOTE)
    if fallback and FALLBACK_NOTE not in notes:
        notes.append(FALLBACK_NOTE)
    return tuple(notes)


def _normalize_level(comprehensiveness: Any) -> str:
    return (
        comprehensiveness
        if comprehensiveness in ("concise", "standard", "detailed")
        else "standard"
    )


def _kicker(interest_name: str, run_date: str, level: str) -> str:
    return f"{interest_name} · Market Update · {run_date} · {level}"


def market_document(
    *,
    payload: dict[str, Any] | None,
    raw: str,
    observations: list[Any],
    unavailable: list[dict[str, Any]],
    articles: list[dict[str, Any]],
    selected_ids: list[Any],
    notes: list[str],
    interest_name: str,
    run_date: str,
    comprehensiveness: str,
) -> Document:
    """Compose the market-update document, falling back on any invalid payload."""
    observation_list = list(observations or [])
    unavailable_list = list(unavailable or [])
    article_list = list(articles or [])
    note_list = [_text(note) for note in (notes or []) if _text(note)]
    level = _normalize_level(comprehensiveness)

    if not isinstance(payload, dict):
        return fallback_document(
            observations=observation_list,
            unavailable=unavailable_list,
            notes=note_list,
            selected_ids=selected_ids,
            interest_name=interest_name,
            run_date=run_date,
            comprehensiveness=level,
            reason="model response did not contain a JSON object",
            articles=article_list,
        )

    errors = validate_market_payload(
        payload, observation_list, article_list, selected_ids
    )
    if errors:
        return fallback_document(
            observations=observation_list,
            unavailable=unavailable_list,
            notes=note_list,
            selected_ids=selected_ids,
            interest_name=interest_name,
            run_date=run_date,
            comprehensiveness=level,
            reason=validation_failure_reason(errors),
            articles=article_list,
        )

    article_ids = [
        article_id
        for article_id in (payload.get("article_ids") or [])
        if isinstance(article_id, int) and not isinstance(article_id, bool)
    ]

    sections: list[Section] = []

    headline_points = _string_list(payload.get("headline_points"))
    commentary = _string_list(payload.get("commentary"))
    headline_blocks: list[Any] = []
    if headline_points:
        headline_blocks.append(Bullets(tuple(headline_points)))
    for paragraph in commentary:
        headline_blocks.append(Paragraph(paragraph))
    if not headline_blocks:
        headline_blocks.append(
            Paragraph(
                "No sourced cross-asset commentary was available in the current run."
            )
        )
    sections.append(
        Section(heading="Cross-asset headline", blocks=tuple(headline_blocks))
    )

    moves = payload.get("key_moves") if isinstance(payload.get("key_moves"), list) else []
    move_lines: list[str] = []
    for move in moves:
        if not isinstance(move, dict):
            continue
        text = _text(move.get("text"))
        if not text:
            continue
        explanation = _text(move.get("explanation"))
        raw_ids = move.get("observation_ids") if isinstance(move.get("observation_ids"), list) else []
        obs_ids = [str(item) for item in raw_ids if isinstance(item, str) and item]
        line = text
        if obs_ids:
            line += f" [observations: {', '.join(obs_ids)}]"
        if explanation:
            line += f" — {explanation}"
        move_lines.append(line)
    if move_lines:
        sections.append(
            Section(heading="Key moves", blocks=(Bullets(tuple(move_lines)),))
        )
    else:
        sections.append(
            Section(heading="Key moves", blocks=(Paragraph(NO_SIGNIFICANT_MOVES),))
        )

    if level in ("standard", "detailed"):
        sections.append(
            _simple_section(
                "Regional and sector movements",
                _string_list(payload.get("regional_movements")),
                "regional or sector movement coverage",
            )
        )
        sections.append(
            _simple_section(
                "Economic releases and policy decisions",
                _string_list(payload.get("economic_releases")),
                "economic release or policy coverage",
            )
        )
        sections.append(
            _simple_section(
                "Day ahead",
                _string_list(payload.get("day_ahead")),
                "day-ahead calendar",
            )
        )

    if level == "detailed":
        sections.append(
            _simple_section(
                "Cross-asset interactions",
                _string_list(payload.get("cross_asset_interactions")),
                "cross-asset interaction analysis",
            )
        )
        sections.append(
            _alternative_section(
                _string_list(payload.get("alternative_explanations"))
            )
        )
        sections.append(
            _simple_section(
                "Watchlist",
                _string_list(payload.get("watchlist")),
                "watchlist item",
            )
        )

    sections.append(_observations_section(observation_list, level))
    availability = _availability_section(observation_list, unavailable_list)
    if availability is not None:
        sections.append(availability)
    reporting = _reporting_section(article_list, article_ids)
    if reporting is not None:
        sections.append(reporting)
    sections.append(
        _status_section(
            caveats=_string_list(payload.get("caveats")),
            provided_notes=note_list,
            unavailable=unavailable_list,
            observations=observation_list,
            cited_articles=bool(article_ids),
        )
    )

    return Document(
        headline=_text(payload.get("headline")),
        deck=_text(payload.get("deck")),
        kicker=_kicker(interest_name, run_date, level),
        sections=tuple(sections),
        footer_note=compose.footer_note(interest_name),
        notes=_document_notes(note_list, cited_articles=bool(article_ids)),
    )


def fallback_document(
    *,
    observations: list[Any],
    unavailable: list[dict[str, Any]],
    notes: list[str],
    selected_ids: list[Any],
    interest_name: str,
    run_date: str,
    comprehensiveness: str,
    reason: str,
    articles: list[dict[str, Any]],
) -> Document:
    """Deterministic data-led update when model commentary is withheld."""
    observation_list = list(observations or [])
    unavailable_list = list(unavailable or [])
    note_list = [_text(note) for note in (notes or []) if _text(note)]
    level = _normalize_level(comprehensiveness)
    reason_text = _text(reason) or "model commentary was unavailable"

    sections: list[Section] = [_observations_section(observation_list, level)]
    availability = _availability_section(observation_list, unavailable_list)
    if availability is not None:
        sections.append(availability)
    sections.append(
        _status_section(
            caveats=[],
            provided_notes=note_list,
            unavailable=unavailable_list,
            observations=observation_list,
            cited_articles=False,
            extra_paragraphs=(
                f"Model commentary was withheld: {reason_text}.",
                "No sourced commentary was published; this update contains only "
                "deterministic sourced observations and disclosures.",
            ),
        )
    )
    return Document(
        headline=f"Market update — {interest_name} · {run_date}",
        deck=(
            "Data-led market summary; model commentary was withheld "
            f"({reason_text})."
        ),
        kicker=_kicker(interest_name, run_date, level),
        sections=tuple(sections),
        footer_note=compose.footer_note(interest_name),
        notes=_document_notes(note_list, cited_articles=False, fallback=True),
    )
