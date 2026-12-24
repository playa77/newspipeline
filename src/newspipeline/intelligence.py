"""One-time per-theme intelligence-analysis validation and documents.

The model answers with a structured JSON payload (schema in
prompts_intelligence.py). This module resolves the theme's current-run
evidence items, validates the payload against the established procedure and
traceability rules, and composes either the compliant report document or an
explicit failure/no-evidence disclosure. Nothing here invents content: every
report section is derived from the supplied evidence items and validated
payload.
"""

# version: 0.1.3

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import date as date_cls
from typing import Any

from newspipeline import compose
from newspipeline.document import Bullets, Document, Paragraph, Section, Source
from newspipeline.prompts_intelligence import RAPID_LABEL, REQUIRED_SECTIONS

CONFIDENCE_LEVELS = ("High", "Moderate", "Low")
HYPOTHESIS_KINDS = ("primary", "alternative", "null_no_change", "deception")
HYPOTHESIS_STATUSES = ("retained", "rejected")
MATRIX_LABELS = ("C", "I", "NA")
ASSUMPTION_STATUSES = ("S", "C", "U")
PREMORTEM_DISPOSITIONS = ("accepted", "mitigated", "rejected")
SCENARIO_ROLES = ("mainline", "downside", "upside", "frame_break")
GAP_STATES = ("not_happening", "unobservable", "concealed", "never_sought")

_REQUIRED_TOP_LEVEL = (
    "bottom_line",
    "question",
    "key_judgments",
    "evidence",
    "competing_hypotheses",
    "assumptions",
    "premortem",
    "alternatives",
    "indicators",
    "what_would_change",
    "gaps",
    "confidence_caveats",
    "base_rate",
)

_SOCIAL_LABELS = frozenset({"x", "youtube"})
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NO_CLASS_RE = re.compile(
    r"\b(no usable|no reliable|no reference class|none|not available|"
    r"unavailable|unknown|n/a|insufficient)\b",
    re.IGNORECASE,
)
_QUOTE_PATTERNS = (
    re.compile(r'"([^"\n]{8,})"'),
    re.compile(r"“([^”\n]{8,})”"),
    re.compile(r"„([^“”\n]{8,})[“”]"),
)
_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_NUMBER_RE = re.compile(
    r"(?<![\w])(\d{1,3}(?:,\d{3})+|\d+(?:[.,]\d+)?)(?:\s*(%|percent\b))?",
    re.IGNORECASE,
)
_DATE_TOKEN_RES = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b"),
)


@dataclass(frozen=True)
class EvidenceItem:
    """One current-run article resolved for a theme's analysis."""

    id: str
    article_id: int
    title: str
    url: str
    publisher: str
    date: str
    source_type: str
    content: str
    source_meta: dict[str, Any]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _parse_meta(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _is_social_label(value: str) -> bool:
    lowered = value.strip().lower()
    if not lowered:
        return False
    if lowered in _SOCIAL_LABELS:
        return True
    return lowered.startswith(("x:", "x_", "youtube:", "youtube_")) or (
        "youtube" in lowered
    )


def _meta_is_social(meta: dict[str, Any]) -> bool:
    for field in ("source_id", "content_type", "status"):
        value = meta.get(field)
        if isinstance(value, str) and _is_social_label(value):
            return True
    return False


def _source_type_fields(meta: dict[str, Any]) -> tuple[str, str]:
    content_type = _text(meta.get("content_type"))
    status = _text(meta.get("status"))
    if _is_social_label(content_type):
        content_type = ""
    if _is_social_label(status):
        status = ""
    return content_type, status


def _item_attr(item: Any, name: str, default: Any = "") -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def canonical_source_type(evidence_item: Any) -> str:
    """A non-empty, factual source type for the Sources section.

    Combines content type and source status when both exist (for example
    ``news_reporting (commercial)`` or ``official_statement (official)``), and
    falls back to ``"unspecified"`` so every source always carries a type.
    """
    meta = _parse_meta(_item_attr(evidence_item, "source_meta", None))
    if _meta_is_social(meta):
        meta = {}
    content_type, status = _source_type_fields(meta)
    if content_type and status:
        return f"{content_type} ({status})"
    if content_type or status:
        return content_type or status
    fallback = _text(_item_attr(evidence_item, "source_type", ""))
    if _is_social_label(fallback):
        fallback = ""
    return fallback or "unspecified"


def build_evidence(store: Any, run_id: int, theme: dict[str, Any]) -> list[EvidenceItem]:
    """Resolve a theme's source article indices into current-run evidence items.

    Only articles belonging to ``run_id`` are resolved through
    ``store.get_articles_by_ids``; the theme's index order is preserved and
    IDs are assigned A1..An. Other runs/interests can never appear here.
    """
    raw_ids = _as_dict(theme).get("source_article_ids") or []
    if isinstance(raw_ids, str):
        try:
            raw_ids = json.loads(raw_ids)
        except (TypeError, ValueError):
            raw_ids = []
    if not isinstance(raw_ids, list):
        raw_ids = []
    ids: list[int] = []
    for value in raw_ids:
        if isinstance(value, int) and not isinstance(value, bool):
            if value not in ids:
                ids.append(value)
    articles = store.get_articles_by_ids(run_id, ids)
    items: list[EvidenceItem] = []
    for article in articles:
        meta = _parse_meta(article.get("source_meta"))
        if _meta_is_social(meta):
            # Social metadata/content types are not Phase 1 evidence inputs.
            continue
        content_type, status = _source_type_fields(meta)
        content = article.get("content") or article.get("excerpt") or ""
        items.append(
            EvidenceItem(
                id=f"A{len(items) + 1}",
                article_id=int(article.get("id") or 0),
                title=str(article.get("title") or ""),
                url=str(article.get("url") or ""),
                publisher=str(article.get("feed_name") or ""),
                date=str(article.get("published_at") or "")[:10],
                source_type=content_type or status,
                content=str(content or ""),
                source_meta=meta,
            )
        )
    return items


# ---- probability and diagnostics helpers ------------------------------------


def _no_estimate_reason(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    stripped = text.strip()
    if not stripped.startswith("No estimate"):
        return ""
    remainder = stripped[len("No estimate"):].strip()
    remainder = remainder.lstrip("—–-:.,").strip()
    if not any(char.isalnum() for char in remainder):
        return ""
    return remainder


def _is_justified_no_estimate(text: Any) -> bool:
    return bool(_no_estimate_reason(text))


def has_valid_probability(text: Any) -> bool:
    """A numeric probability/band with %, or a justified "No estimate" refusal."""
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.startswith("No estimate"):
        return _is_justified_no_estimate(stripped)
    lowered = stripped.lower()
    if re.search(r"\d+(?:[.,]\d+)?\s*(?:%|percent\b)", lowered):
        return True
    if (
        re.search(
            r"\b\d+(?:[.,]\d+)?\s*(?:[-–—]|to)\s*\d+(?:[.,]\d+)?\b",
            stripped,
        )
        and ("%" in stripped or "percent" in lowered or "band" in lowered)
    ):
        return True
    return False


def compute_diagnosticity(payload: Any, evidence_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Map each evidence ID to its ACH labels and whether it is diagnostic.

    An item is diagnostic when its labels across hypotheses are not all
    identical and include at least one ``I`` (an all-C, all-NA, all-I or
    NA-only row is non-diagnostic).
    """
    payload_data = _as_dict(payload)
    hypotheses = _as_list(
        _as_dict(payload_data.get("competing_hypotheses")).get("hypotheses")
    )
    result: dict[str, dict[str, Any]] = {}
    for raw_id in evidence_ids or []:
        evidence_id = str(raw_id)
        labels_by_hypothesis: dict[str, str] = {}
        labels: list[str] = []
        for hypothesis in hypotheses:
            if not isinstance(hypothesis, dict):
                continue
            hypothesis_id = _text(hypothesis.get("id"))
            matrix = _as_dict(hypothesis.get("matrix"))
            label = matrix.get(evidence_id)
            label_text = label if isinstance(label, str) else ""
            labels_by_hypothesis[hypothesis_id] = label_text
            if label_text in MATRIX_LABELS:
                labels.append(label_text)
        diagnostic = (
            bool(labels)
            and len(set(labels)) > 1
            and "I" in labels
        )
        result[evidence_id] = {
            "diagnostic": diagnostic,
            "labels": labels_by_hypothesis,
        }
    return result


def is_estimative(payload: Any) -> bool:
    """Whether the payload's question is marked estimative."""
    question = _as_dict(_as_dict(payload).get("question"))
    return question.get("estimative") is True


# ---- validation --------------------------------------------------------------


def _valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    if not _ISO_DATE_RE.match(stripped):
        return False
    try:
        date_cls.fromisoformat(stripped)
    except ValueError:
        return False
    return True


def _validate_probability_text(
    value: Any, field: str, errors: list[str],
) -> None:
    if not _nonempty(value):
        errors.append(f"{field}: must be non-empty")
        return
    if not has_valid_probability(value):
        errors.append(
            f"{field}: must be a percentage, a numeric band, or a justified "
            "'No estimate'"
        )
    if "confidence" in value.lower():
        errors.append(f"{field}: must not contain the word confidence")


def _corpus(evidence: list[EvidenceItem]) -> str:
    parts: list[str] = []
    for item in evidence:
        parts.extend((item.title or "", item.content or "", item.date or ""))
    return "\n".join(parts)


def _quoted_spans(text: str) -> list[str]:
    spans: list[str] = []
    for pattern in _QUOTE_PATTERNS:
        spans.extend(match.group(1) for match in pattern.finditer(text))
    return spans


def _token_in_corpus(token: str, corpus: str) -> bool:
    pattern = re.compile(r"(?<![\d.])" + re.escape(token) + r"(?![\d.])")
    return pattern.search(corpus) is not None


def _numeric_tokens(text: str) -> list[tuple[str, str]]:
    masked = text
    for pattern in _DATE_TOKEN_RES:
        masked = pattern.sub(" ", masked)
    tokens: list[tuple[str, str]] = []
    for match in _NUMBER_RE.finditer(masked):
        number = match.group(1)
        suffix = (match.group(2) or "").lower()
        tokens.append((number, suffix))
    return tokens


def _numeric_token_allowed(
    number: str,
    suffix: str,
    corpus: str,
    *,
    probability_like: bool = False,
) -> bool:
    if suffix:
        # A percentage in prose is treated as probability-like only when it
        # is a plausible probability value.
        try:
            value = float(number.replace(",", ""))
        except ValueError:
            value = -1.0
        return 0.0 <= value <= 100.0
    if probability_like:
        try:
            value = float(number.replace(",", ""))
        except ValueError:
            value = -1.0
        if 0.0 <= value <= 100.0:
            return True
    if _token_in_corpus(number, corpus):
        return True
    if re.fullmatch(r"(19|20)\d{2}", number):
        year = int(number)
        if 1900 <= year <= 2100:
            return True
    return False


def _numeric_traceability_exempt(path: str) -> bool:
    if path == "base_rate" or path.startswith("base_rate."):
        return True
    if re.match(r"alternatives\.(?:scenarios|nightmare)(?:\[|\.|$)", path):
        return True
    # Indicator thresholds are analytical triggers; indicator labels may
    # carry ordinal identifiers (e.g. "Indicator 1") rather than figures.
    return bool(
        re.fullmatch(
            r"indicators\.items\[\d+\]\.(?:indicator|threshold)", path
        )
    )


def _probability_field(path: str) -> bool:
    if path in ("bottom_line.probability", "confidence_caveats.probability_note"):
        return True
    return bool(
        re.fullmatch(r"key_judgments\[\d+\]\.probability", path)
    )


def _evidence_url_field(path: str) -> bool:
    return bool(
        re.fullmatch(r"evidence\.items\[\d+\]\.(?:url|source_url)", path)
    )


def _traceability_errors(
    payload: dict[str, Any], evidence: list[EvidenceItem],
) -> list[str]:
    errors: list[str] = []
    corpus = _corpus(evidence)
    supplied_urls = {item.url for item in evidence if item.url}
    alternatives = _as_dict(payload.get("alternatives"))
    scenario_names = {
        _text(scenario.get("name")).casefold()
        for scenario in _as_list(alternatives.get("scenarios"))
        if isinstance(scenario, dict) and _text(scenario.get("name"))
    }
    nightmare_name = _text(
        _as_dict(alternatives.get("nightmare")).get("name")
    )
    if nightmare_name:
        scenario_names.add(nightmare_name.casefold())

    def check_quotes(text: str, field: str) -> None:
        if not isinstance(text, str) or not text:
            return
        for span in _quoted_spans(text):
            if span in corpus:
                continue
            if span.strip().casefold() in scenario_names:
                continue
            errors.append(
                f"{field}: quoted span not found verbatim in evidence"
            )

    def check_urls(text: str, field: str) -> None:
        if not isinstance(text, str) or not text:
            return
        for match in _URL_RE.finditer(text):
            url = match.group(0).rstrip(".,;:)")
            if url and url not in supplied_urls:
                errors.append(
                    f"{field}: URL is not among the supplied evidence items"
                )

    def check_numbers(
        text: str, field: str, *, probability_like: bool = False
    ) -> None:
        if not isinstance(text, str) or not text:
            return
        # URLs are checked separately above; numeric path segments in a
        # supplied URL are not claims.
        scrubbed = _URL_RE.sub(" ", text)
        for number, suffix in _numeric_tokens(scrubbed):
            if not _numeric_token_allowed(
                number, suffix, corpus, probability_like=probability_like
            ):
                errors.append(
                    f"{field}: numeric token not traceable to evidence"
                )

    # Every model-authored string is quote-checked. Numeric traceability
    # applies everywhere except deliberate analytical exemptions
    # (indicator labels/thresholds, scenarios/nightmare, base-rate fields).
    # Model-supplied top-level ``sources`` are ignored/optional and skipped.
    def walk(value: Any, path: str) -> None:
        if isinstance(value, str):
            if not value or not path:
                return
            if _evidence_url_field(path):
                return
            check_quotes(value, path)
            check_urls(value, path)
            if not _numeric_traceability_exempt(path):
                check_numbers(
                    value,
                    path,
                    probability_like=_probability_field(path),
                )
            return
        if isinstance(value, dict):
            for key, child in value.items():
                if not path and key == "sources":
                    continue
                walk(child, f"{path}.{key}" if path else str(key))
            return
        if isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{path}[{index}]")

    walk(payload, "")

    evidence_obj = _as_dict(payload.get("evidence"))
    for index, raw in enumerate(_as_list(evidence_obj.get("items"))):
        if not isinstance(raw, dict):
            continue
        for url_field in ("url", "source_url"):
            value = raw.get(url_field)
            if isinstance(value, str) and value.strip():
                if value.strip() not in supplied_urls:
                    errors.append(
                        f"evidence.items[{index}].{url_field}: URL is not among "
                        "the supplied evidence items"
                    )
    return errors


def validate_analysis(payload: dict, evidence: list[EvidenceItem]) -> list[str]:
    """Return every validation error for an intelligence payload.

    An empty list means the payload is compliant with the twelve-section
    procedure, refusal rules, ACH requirements, and evidence traceability.
    """
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["payload must be a JSON object"]
    evidence_items = list(evidence or [])
    supplied_ids = [item.id for item in evidence_items]
    supplied_set = set(supplied_ids)

    for key in _REQUIRED_TOP_LEVEL:
        if key not in payload:
            errors.append(f"missing required top-level key: {key}")

    bottom_line = payload.get("bottom_line")
    bottom_probability = ""
    if not isinstance(bottom_line, dict):
        errors.append("bottom_line must be an object")
    else:
        if not _nonempty(bottom_line.get("judgment")):
            errors.append("bottom_line.judgment must be non-empty")
        bottom_probability = _text(bottom_line.get("probability"))
        _validate_probability_text(
            bottom_line.get("probability"),
            "bottom_line.probability",
            errors,
        )
        confidence = _text(bottom_line.get("confidence"))
        if confidence not in CONFIDENCE_LEVELS:
            errors.append(
                "bottom_line.confidence must be High, Moderate, or Low"
            )
        if not _nonempty(bottom_line.get("confidence_basis")):
            errors.append("bottom_line.confidence_basis must be non-empty")

    question = payload.get("question")
    refusal_required = False
    if not isinstance(question, dict):
        errors.append("question must be an object")
    else:
        if not _nonempty(question.get("question")):
            errors.append("question.question must be non-empty")
        resolution = _text(question.get("resolution_criteria"))
        resolution_note = (
            _text(question.get("resolution_criteria_note"))
            or _text(question.get("resolution_criteria_explanation"))
            or _text(question.get("resolution_note"))
            or _text(question.get("resolution_explanation"))
        )
        if not resolution and not resolution_note:
            errors.append(
                "question.resolution_criteria or an explicit explanation note "
                "must be non-empty"
            )
        if not _nonempty(question.get("awareness")):
            errors.append("question.awareness must be non-empty")
        for flag in ("estimative", "cloud_like", "unfalsifiable", "insider_concealed"):
            if not isinstance(question.get(flag), bool):
                errors.append(f"question.{flag} must be a boolean")
        horizon = question.get("horizon_years")
        if not _is_number(horizon):
            errors.append("question.horizon_years must be a number")
        if not isinstance(question.get("refusal_test_failed"), str):
            errors.append("question.refusal_test_failed must be a string")
        refusal_required = any(
            question.get(flag) is True
            for flag in ("cloud_like", "unfalsifiable", "insider_concealed")
        )
        if _is_number(horizon) and float(horizon) > 5:
            refusal_required = True

    key_judgments = payload.get("key_judgments")
    key_probabilities: list[str] = []
    if not isinstance(key_judgments, list):
        errors.append("key_judgments must be a list")
    else:
        if not 3 <= len(key_judgments) <= 5:
            errors.append("key_judgments must contain three to five entries")
        for index, judgment in enumerate(key_judgments):
            if not isinstance(judgment, dict):
                errors.append(f"key_judgments[{index}] must be an object")
                continue
            if not _nonempty(judgment.get("text")):
                errors.append(f"key_judgments[{index}].text must be non-empty")
            _validate_probability_text(
                judgment.get("probability"),
                f"key_judgments[{index}].probability",
                errors,
            )
            key_probabilities.append(_text(judgment.get("probability")))

    if refusal_required:
        refusal_test = (
            _text(question.get("refusal_test_failed"))
            if isinstance(question, dict)
            else ""
        )
        if not refusal_test:
            errors.append(
                "question.refusal_test_failed must name the failed refusal test "
                "and missing discriminator"
            )
        if bottom_probability and not _is_justified_no_estimate(bottom_probability):
            errors.append(
                "refusal question requires bottom_line.probability to be a "
                "justified 'No estimate'"
            )
        if not bottom_probability:
            errors.append(
                "refusal question requires bottom_line.probability to be a "
                "justified 'No estimate'"
            )
        for index, probability in enumerate(key_probabilities):
            if probability and not _is_justified_no_estimate(probability):
                errors.append(
                    f"refusal question requires key_judgments[{index}].probability "
                    "to be a justified 'No estimate'"
                )
            elif not probability:
                errors.append(
                    f"refusal question requires key_judgments[{index}].probability "
                    "to be a justified 'No estimate'"
                )

    evidence_obj = payload.get("evidence")
    if not isinstance(evidence_obj, dict):
        errors.append("evidence must be an object")
    else:
        items = evidence_obj.get("items")
        if not isinstance(items, list) or not items:
            errors.append("evidence.items must be a non-empty list")
            items = []
        if not supplied_ids:
            errors.append("no supplied evidence items are available to cite")
        seen_ids: set[str] = set()
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"evidence.items[{index}] must be an object")
                continue
            evidence_id = _text(item.get("evidence_id"))
            if not evidence_id:
                errors.append(
                    f"evidence.items[{index}].evidence_id must be non-empty"
                )
            elif evidence_id not in supplied_set:
                errors.append(
                    f"evidence.items[{index}].evidence_id is not a supplied "
                    "evidence item"
                )
            elif evidence_id in seen_ids:
                errors.append(
                    f"evidence.items[{index}].evidence_id duplicates an earlier "
                    "evidence id"
                )
            if evidence_id:
                seen_ids.add(evidence_id)
            for field_name in ("item", "reliability_access", "supports", "rules_out"):
                if not _nonempty(item.get(field_name)):
                    errors.append(
                        f"evidence.items[{index}].{field_name} must be non-empty"
                    )
        item_dicts = [item for item in items if isinstance(item, dict)]
        if "strongest" in evidence_obj:
            if not _nonempty(evidence_obj.get("strongest")):
                errors.append("evidence.strongest must be non-empty")
        elif not any(_nonempty(item.get("strongest")) for item in item_dicts):
            errors.append("evidence.strongest must be non-empty")
        if "thinnest" in evidence_obj:
            if not _nonempty(evidence_obj.get("thinnest")):
                errors.append("evidence.thinnest must be non-empty")
        elif not any(_nonempty(item.get("thinnest")) for item in item_dicts):
            errors.append("evidence.thinnest must be non-empty")

    competing = payload.get("competing_hypotheses")
    if not isinstance(competing, dict):
        errors.append("competing_hypotheses must be an object")
    else:
        hypotheses = competing.get("hypotheses")
        if not isinstance(hypotheses, list):
            errors.append("competing_hypotheses.hypotheses must be a list")
            hypotheses = []
        if len(hypotheses) < 3:
            errors.append(
                "competing_hypotheses.hypotheses must contain at least three "
                "mutually exclusive hypotheses"
            )
        seen_hypothesis_ids: set[str] = set()
        kinds: set[str] = set()
        for index, hypothesis in enumerate(hypotheses):
            if not isinstance(hypothesis, dict):
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}] must be an object"
                )
                continue
            hypothesis_id = _text(hypothesis.get("id"))
            if not hypothesis_id:
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].id must be non-empty"
                )
            elif hypothesis_id in seen_hypothesis_ids:
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].id duplicates an "
                    "earlier hypothesis id"
                )
            if hypothesis_id:
                seen_hypothesis_ids.add(hypothesis_id)
            if not _nonempty(hypothesis.get("text")):
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].text must be "
                    "non-empty"
                )
            kind = _text(hypothesis.get("kind"))
            if kind not in HYPOTHESIS_KINDS:
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].kind is not allowed"
                )
            if kind:
                kinds.add(kind)
            rank = hypothesis.get("rank")
            if (
                not isinstance(rank, int)
                or isinstance(rank, bool)
                or rank < 1
            ):
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].rank must be an "
                    "integer of at least one"
                )
            status = _text(hypothesis.get("status"))
            if status not in HYPOTHESIS_STATUSES:
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].status is not allowed"
                )
            if status == "rejected" and not _nonempty(
                hypothesis.get("rejection_reason")
            ):
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].rejection_reason "
                    "must be non-empty for a rejected hypothesis"
                )
            matrix = hypothesis.get("matrix")
            if not isinstance(matrix, dict):
                errors.append(
                    f"competing_hypotheses.hypotheses[{index}].matrix must be an "
                    "object"
                )
                matrix = {}
            for evidence_id in supplied_ids:
                if evidence_id not in matrix:
                    errors.append(
                        f"competing_hypotheses.hypotheses[{index}].matrix must map "
                        f"every supplied evidence id, including {evidence_id}"
                    )
            for key, value in matrix.items():
                if key not in supplied_set:
                    errors.append(
                        f"competing_hypotheses.hypotheses[{index}].matrix "
                        "references an unsupplied evidence id"
                    )
                if not isinstance(value, str) or value not in MATRIX_LABELS:
                    errors.append(
                        f"competing_hypotheses.hypotheses[{index}].matrix contains "
                        "a label other than C, I, or NA"
                    )
            if supplied_ids:
                inconsistent = [
                    matrix.get(evidence_id)
                    for evidence_id in supplied_ids
                    if matrix.get(evidence_id) == "I"
                ]
                if not inconsistent:
                    errors.append(
                        f"competing_hypotheses.hypotheses[{index}] must have at "
                        "least one I cell"
                    )
        if "null_no_change" not in kinds:
            errors.append(
                "competing_hypotheses must include a null/no-change hypothesis"
            )
        if "deception" not in kinds:
            reason = _text(competing.get("deception_not_applicable_reason"))
            if not reason:
                errors.append(
                    "competing_hypotheses must include a deception hypothesis or "
                    "a non-empty deception_not_applicable_reason"
                )
        if not _nonempty(competing.get("ranking")):
            errors.append("competing_hypotheses.ranking must be non-empty")
        if supplied_ids:
            diagnostics = compute_diagnosticity(payload, supplied_ids)
            if all(
                diagnostics[evidence_id]["diagnostic"]
                for evidence_id in supplied_ids
            ):
                errors.append(
                    "competing_hypotheses must identify at least one "
                    "non-diagnostic evidence item"
                )

    assumptions = payload.get("assumptions")
    assumption_statuses: list[str] = []
    if not isinstance(assumptions, list):
        errors.append("assumptions must be a list")
    else:
        if not assumptions:
            errors.append("assumptions must be a non-empty list")
        for index, assumption in enumerate(assumptions):
            if not isinstance(assumption, dict):
                errors.append(f"assumptions[{index}] must be an object")
                continue
            if not _nonempty(assumption.get("assumption")):
                errors.append(
                    f"assumptions[{index}].assumption must be non-empty"
                )
            status = _text(assumption.get("status"))
            if status not in ASSUMPTION_STATUSES:
                errors.append(f"assumptions[{index}].status must be S, C, or U")
            else:
                assumption_statuses.append(status)
            for field_name in ("if_false", "falsifier"):
                if not _nonempty(assumption.get(field_name)):
                    errors.append(
                        f"assumptions[{index}].{field_name} must be non-empty"
                    )
        if "U" not in assumption_statuses and not _nonempty(
            payload.get("unsupported_assumption_note")
        ):
            errors.append(
                "unsupported_assumption_note must be non-empty when no "
                "assumption has status U"
            )

    premortem = payload.get("premortem")
    if not isinstance(premortem, list):
        errors.append("premortem must be a list")
    else:
        if not premortem:
            errors.append("premortem must be a non-empty list")
        for index, cause in enumerate(premortem):
            if not isinstance(cause, dict):
                errors.append(f"premortem[{index}] must be an object")
                continue
            if not _nonempty(cause.get("cause")):
                errors.append(f"premortem[{index}].cause must be non-empty")
            if _text(cause.get("disposition")) not in PREMORTEM_DISPOSITIONS:
                errors.append(
                    f"premortem[{index}].disposition must be accepted, "
                    "mitigated, or rejected"
                )
            if not _nonempty(cause.get("reason")):
                errors.append(f"premortem[{index}].reason must be non-empty")

    estimative_question = is_estimative(payload)
    alternatives = payload.get("alternatives")
    alternatives_applicable = False
    if not isinstance(alternatives, dict):
        errors.append("alternatives must be an object")
    else:
        if not isinstance(alternatives.get("applicable"), bool):
            errors.append("alternatives.applicable must be a boolean")
        alternatives_applicable = alternatives.get("applicable") is True
        if estimative_question and not alternatives_applicable:
            errors.append(
                "alternatives.applicable must be true for an estimative question"
            )
        if alternatives_applicable:
            drivers = alternatives.get("drivers")
            if not isinstance(drivers, list) or not 3 <= len(drivers) <= 5:
                errors.append("alternatives.drivers must contain three to five strings")
            elif not all(_nonempty(driver) for driver in drivers):
                errors.append("alternatives.drivers entries must be non-empty")
            scenarios = alternatives.get("scenarios")
            scenario_names: set[str] = set()
            scenario_roles: list[str] = []
            if not isinstance(scenarios, list) or len(scenarios) != 4:
                errors.append("alternatives.scenarios must contain exactly four scenarios")
                scenarios = []
            for index, scenario in enumerate(scenarios):
                if not isinstance(scenario, dict):
                    errors.append(
                        f"alternatives.scenarios[{index}] must be an object"
                    )
                    continue
                name = _text(scenario.get("name"))
                if not name:
                    errors.append(
                        f"alternatives.scenarios[{index}].name must be non-empty"
                    )
                elif name.lower() in scenario_names:
                    errors.append(
                        f"alternatives.scenarios[{index}].name must be unique"
                    )
                if name:
                    scenario_names.add(name.lower())
                role = _text(scenario.get("role"))
                if role not in SCENARIO_ROLES:
                    errors.append(
                        f"alternatives.scenarios[{index}].role must be mainline, "
                        "downside, upside, or frame_break"
                    )
                scenario_roles.append(role)
            if set(scenario_roles) != set(SCENARIO_ROLES):
                errors.append(
                    "alternatives.scenarios must cover mainline, downside, "
                    "upside, and frame_break with unique roles"
                )
            nightmare = alternatives.get("nightmare")
            if not isinstance(nightmare, dict):
                errors.append("alternatives.nightmare must be an object")
            else:
                nightmare_name = _text(nightmare.get("name"))
                nightmare_description = _text(nightmare.get("description"))
                if not nightmare_name:
                    errors.append("alternatives.nightmare.name must be non-empty")
                elif nightmare_name.lower() in scenario_names:
                    errors.append(
                        "alternatives.nightmare.name must be distinct from the "
                        "four ranked scenarios"
                    )
                if not nightmare_description:
                    errors.append(
                        "alternatives.nightmare.description must be non-empty"
                    )
        else:
            if not _nonempty(alternatives.get("explanation")):
                errors.append(
                    "alternatives.explanation must be non-empty when scenarios "
                    "are not applicable"
                )

    indicators = payload.get("indicators")
    if not isinstance(indicators, dict):
        errors.append("indicators must be an object")
    else:
        if not isinstance(indicators.get("applicable"), bool):
            errors.append("indicators.applicable must be a boolean")
        indicators_applicable = indicators.get("applicable") is True
        explanation = _text(indicators.get("explanation"))
        if estimative_question and not indicators_applicable:
            errors.append(
                "indicators.applicable must be true for an estimative question"
            )
        if alternatives_applicable and not indicators_applicable:
            errors.append(
                "indicators.applicable must be true when "
                "alternatives.applicable is true"
            )
        if (
            not indicators_applicable
            or not alternatives_applicable
            or not estimative_question
        ) and not explanation:
            errors.append(
                "indicators.explanation must be non-empty when indicators are "
                "not applicable or the question is non-estimative"
            )
        items = indicators.get("items")
        if indicators_applicable:
            if not isinstance(items, list) or not 5 <= len(items) <= 9:
                errors.append(
                    "indicators.items must contain five to nine indicators"
                )
                items = []
            for index, indicator in enumerate(items):
                if not isinstance(indicator, dict):
                    errors.append(f"indicators.items[{index}] must be an object")
                    continue
                for field_name in (
                    "indicator",
                    "definition",
                    "threshold",
                    "source",
                    "discriminates",
                ):
                    if not _nonempty(indicator.get(field_name)):
                        errors.append(
                            f"indicators.items[{index}].{field_name} must be "
                            "non-empty"
                        )
                review_date = indicator.get("review_date")
                if not _nonempty(review_date):
                    errors.append(
                        f"indicators.items[{index}].review_date must be non-empty"
                    )
                elif not _valid_iso_date(review_date):
                    errors.append(
                        f"indicators.items[{index}].review_date must be an ISO "
                        "YYYY-MM-DD date"
                    )
        elif items is not None and not isinstance(items, list):
            errors.append("indicators.items must be a list")

    what_would_change = payload.get("what_would_change")
    if not isinstance(what_would_change, list):
        errors.append("what_would_change must be a list")
    else:
        if not what_would_change:
            errors.append("what_would_change must be a non-empty list")
        for index, observable in enumerate(what_would_change):
            if not isinstance(observable, dict):
                errors.append(f"what_would_change[{index}] must be an object")
                continue
            if not _nonempty(observable.get("observable")):
                errors.append(
                    f"what_would_change[{index}].observable must be non-empty"
                )
            if not _nonempty(observable.get("date")):
                errors.append(
                    f"what_would_change[{index}].date must be non-empty"
                )

    gaps = payload.get("gaps")
    if not isinstance(gaps, list):
        errors.append("gaps must be a list")
    else:
        if not gaps:
            errors.append("gaps must be a non-empty list")
        for index, gap in enumerate(gaps):
            if not isinstance(gap, dict):
                errors.append(f"gaps[{index}] must be an object")
                continue
            if not _nonempty(gap.get("gap")):
                errors.append(f"gaps[{index}].gap must be non-empty")
            if _text(gap.get("state")) not in GAP_STATES:
                errors.append(
                    f"gaps[{index}].state must be not_happening, unobservable, "
                    "concealed, or never_sought"
                )
            if not _nonempty(gap.get("where")):
                errors.append(f"gaps[{index}].where must be non-empty")

    caveats = payload.get("confidence_caveats")
    if not isinstance(caveats, dict):
        errors.append("confidence_caveats must be an object")
    else:
        for field_name in ("probability_note", "confidence_basis", "limits"):
            if not _nonempty(caveats.get(field_name)):
                errors.append(
                    f"confidence_caveats.{field_name} must be non-empty"
                )

    base_rate = payload.get("base_rate")
    if not isinstance(base_rate, dict):
        errors.append("base_rate must be an object")
    else:
        for field_name in ("reference_class", "rate", "benchmark"):
            if not _nonempty(base_rate.get(field_name)):
                errors.append(f"base_rate.{field_name} must be non-empty")
        reference_class = _text(base_rate.get("reference_class"))
        rate = _text(base_rate.get("rate"))
        if reference_class and _NO_CLASS_RE.search(reference_class):
            lowered_rate = rate.lower()
            has_bound = bool(re.search(r"\d", rate)) or any(
                word in lowered_rate
                for word in (
                    "bound",
                    "bounded",
                    "floor",
                    "ceiling",
                    "range",
                    "between",
                    "justif",
                )
            )
            has_lower_confidence = any(
                phrase in lowered_rate
                for phrase in (
                    "lower confidence",
                    "lower-confidence",
                    "confidence is lower",
                    "confidence lower",
                    "low confidence",
                    "weaker than a rate",
                    "weaker than",
                )
            )
            if not has_bound or not has_lower_confidence:
                errors.append(
                    "base_rate.rate must contain a bound or justification and a "
                    "lower-confidence statement when no usable reference class "
                    "exists"
                )

    errors.extend(_traceability_errors(payload, evidence_items))
    return errors


# ---- document composition ----------------------------------------------------


def _kicker(interest_name: str, run_date: str, rapid: bool) -> str:
    parts = [f"{interest_name} · Intelligence analysis"]
    if run_date:
        parts.append(run_date)
    if rapid:
        parts.append(RAPID_LABEL)
    return " · ".join(parts)


def _notes(rapid: bool) -> tuple[str, ...]:
    return (RAPID_LABEL,) if rapid else ()


def _compact(items: list[str]) -> tuple[str, ...]:
    return tuple(item for item in items if item and item.strip())


def _theme_title(theme: Any) -> str:
    return _text(_as_dict(theme).get("title")) or "Intelligence analysis"


def _theme_description(theme: Any) -> str:
    return _text(_as_dict(theme).get("description"))


def analysis_document(
    payload: dict[str, Any],
    evidence: list[EvidenceItem],
    *,
    theme: dict[str, Any],
    interest_name: str,
    run_date: str,
    rapid: bool = False,
) -> Document:
    """Compose the twelve-section intelligence report from a valid payload."""
    payload_data = payload if isinstance(payload, dict) else {}
    evidence_items = list(evidence or [])
    by_id = {item.id: item for item in evidence_items}
    evidence_ids = [item.id for item in evidence_items]

    bottom_line = _as_dict(payload_data.get("bottom_line"))
    judgment = _text(bottom_line.get("judgment")) or "No judgment provided."
    probability = _text(bottom_line.get("probability")) or (
        "No estimate — not provided"
    )
    confidence = _text(bottom_line.get("confidence")) or "Low"
    confidence_basis = (
        _text(bottom_line.get("confidence_basis")) or "Not provided."
    )

    sections: list[Section] = []

    # 1. Bottom line
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[0],
            blocks=(
                Paragraph(f"Judgment: {judgment}"),
                Bullets(
                    (
                        f"Probability: {probability}",
                        f"Confidence: {confidence} — {confidence_basis}",
                    )
                ),
            ),
        )
    )

    # 2. The question
    question = _as_dict(payload_data.get("question"))
    question_text = _text(question.get("question")) or "Not provided."
    resolution = (
        _text(question.get("resolution_criteria"))
        or _text(question.get("resolution_criteria_note"))
        or _text(question.get("resolution_criteria_explanation"))
        or _text(question.get("resolution_note"))
        or _text(question.get("resolution_explanation"))
        or "Not provided."
    )
    awareness = _text(question.get("awareness")) or "Not provided."
    flag_bits = [
        f"Estimative: {'yes' if question.get('estimative') is True else 'no'}",
        (
            "Cloud-like: "
            f"{'yes' if question.get('cloud_like') is True else 'no'}; "
            "unfalsifiable: "
            f"{'yes' if question.get('unfalsifiable') is True else 'no'}; "
            "insider-concealed: "
            f"{'yes' if question.get('insider_concealed') is True else 'no'}"
        ),
    ]
    horizon = question.get("horizon_years")
    if _is_number(horizon):
        flag_bits.append(f"Horizon: {horizon} years")
    refusal_test = _text(question.get("refusal_test_failed"))
    if refusal_test:
        flag_bits.append(f"Refusal test failed: {refusal_test}")
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[1],
            blocks=(
                Paragraph(f"Question: {question_text}"),
                Bullets(
                    _compact(
                        [
                            f"Resolution criteria: {resolution}",
                            f"Awareness: {awareness}",
                            *flag_bits,
                        ]
                    )
                ),
            ),
        )
    )

    # 3. Key judgments
    key_bullets: list[str] = []
    for index, raw in enumerate(
        _as_list(payload_data.get("key_judgments")), 1
    ):
        data = _as_dict(raw)
        text = _text(data.get("text")) or "Not provided."
        probability_value = _text(data.get("probability")) or (
            "No estimate — not provided"
        )
        key_bullets.append(
            f"{index}. {text} — Probability: {probability_value}"
        )
    if not key_bullets:
        key_bullets = ["No key judgments were provided."]
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[2],
            blocks=(Bullets(tuple(key_bullets)),),
        )
    )

    # 4. Evidence base
    evidence_obj = _as_dict(payload_data.get("evidence"))
    evidence_bullets: list[str] = []
    for raw in _as_list(evidence_obj.get("items")):
        data = _as_dict(raw)
        evidence_id = _text(data.get("evidence_id")) or "unknown"
        supplied = by_id.get(evidence_id)
        if supplied is not None:
            source_title = supplied.title or supplied.url or "Untitled"
            publisher = supplied.publisher or "unknown publisher"
            date_value = supplied.date or "undated"
            source_type = canonical_source_type(supplied)
            url = supplied.url or ""
        else:
            source_title = "unknown source"
            publisher = "unknown publisher"
            date_value = "undated"
            source_type = "unspecified"
            url = ""
        row = (
            f"{evidence_id} | Item: {_text(data.get('item'))} | "
            f"Source: {source_title} — {publisher}, {date_value} — "
            f"{source_type} | URL: {url} | "
            f"Reliability/access: {_text(data.get('reliability_access'))} | "
            f"Supports: {_text(data.get('supports'))} | "
            f"Rules out: {_text(data.get('rules_out'))}"
        )
        if _text(data.get("strongest")):
            row += f" | Strongest: {_text(data.get('strongest'))}"
        if _text(data.get("thinnest")):
            row += f" | Thinnest: {_text(data.get('thinnest'))}"
        evidence_bullets.append(row)
    if not evidence_bullets:
        evidence_bullets = ["No evidence rows were provided."]
    strongest_text = _text(evidence_obj.get("strongest"))
    if not strongest_text:
        strongest_text = "; ".join(
            f"{_text(_as_dict(raw).get('evidence_id'))}: "
            f"{_text(_as_dict(raw).get('strongest'))}"
            for raw in _as_list(evidence_obj.get("items"))
            if _text(_as_dict(raw).get("strongest"))
        )
    thinnest_text = _text(evidence_obj.get("thinnest"))
    if not thinnest_text:
        thinnest_text = "; ".join(
            f"{_text(_as_dict(raw).get('evidence_id'))}: "
            f"{_text(_as_dict(raw).get('thinnest'))}"
            for raw in _as_list(evidence_obj.get("items"))
            if _text(_as_dict(raw).get("thinnest"))
        )
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[3],
            blocks=(
                Bullets(tuple(evidence_bullets)),
                Paragraph(
                    "Strongest evidence: " + (strongest_text or "Not provided.")
                ),
                Paragraph(
                    "Thinnest evidence: " + (thinnest_text or "Not provided.")
                ),
            ),
        )
    )

    # 5. Competing hypotheses
    competing = _as_dict(payload_data.get("competing_hypotheses"))
    hypothesis_bullets: list[str] = []
    for raw in _as_list(competing.get("hypotheses")):
        data = _as_dict(raw)
        hypothesis_id = _text(data.get("id")) or "?"
        kind = _text(data.get("kind")) or "unspecified"
        status = _text(data.get("status")) or "unspecified"
        rank = data.get("rank")
        text = _text(data.get("text")) or "Not provided."
        matrix = _as_dict(data.get("matrix"))
        matrix_row = ", ".join(
            f"{evidence_id}="
            f"{matrix.get(evidence_id) if isinstance(matrix.get(evidence_id), str) else '?'}"
            for evidence_id in evidence_ids
        ) or "no supplied evidence"
        line = (
            f"{hypothesis_id} [{kind}] — {text} | Rank: {rank} | "
            f"Status: {status} | ACH: {matrix_row}"
        )
        rejection_reason = _text(data.get("rejection_reason"))
        if rejection_reason:
            line += f" | Rejection reason: {rejection_reason}"
        hypothesis_bullets.append(line)
    if not hypothesis_bullets:
        hypothesis_bullets = ["No hypotheses were provided."]

    diagnostics = compute_diagnosticity(payload_data, evidence_ids)
    diagnostic_bullets: list[str] = []
    non_diagnostic_ids: list[str] = []
    for evidence_id in evidence_ids:
        info = diagnostics.get(evidence_id, {"diagnostic": False, "labels": {}})
        if not info["diagnostic"]:
            non_diagnostic_ids.append(evidence_id)
        labels = "; ".join(
            f"{hypothesis_id}={label}"
            for hypothesis_id, label in info["labels"].items()
        )
        diagnostic_bullets.append(
            f"Diagnosticity for {evidence_id}: "
            f"{'diagnostic' if info['diagnostic'] else 'non-diagnostic'}"
            + (f" ({labels})" if labels else "")
        )
    diagnostic_bullets.append(
        "Non-diagnostic evidence items: "
        + (", ".join(non_diagnostic_ids) if non_diagnostic_ids else "none")
    )
    deception_reason = _text(competing.get("deception_not_applicable_reason"))
    if deception_reason:
        diagnostic_bullets.append(
            f"Deception hypothesis not applicable: {deception_reason}"
        )
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[4],
            blocks=(
                Bullets(tuple(hypothesis_bullets)),
                Bullets(tuple(diagnostic_bullets)),
                Paragraph(
                    "Ranking: "
                    + (_text(competing.get("ranking")) or "Not provided.")
                ),
            ),
        )
    )

    # 6. Assumptions
    assumption_bullets: list[str] = []
    assumptions = _as_list(payload_data.get("assumptions"))
    for raw in assumptions:
        data = _as_dict(raw)
        status = _text(data.get("status")) or "?"
        assumption = _text(data.get("assumption")) or "Not provided."
        if_false = _text(data.get("if_false")) or "Not provided."
        falsifier = _text(data.get("falsifier")) or "Not provided."
        assumption_bullets.append(
            f"[{status}] {assumption} — If false: {if_false} — "
            f"Falsifier: {falsifier}"
        )
    if not assumption_bullets:
        assumption_bullets = ["No assumptions were provided."]
    assumption_blocks: list[Any] = [Bullets(tuple(assumption_bullets))]
    unsupported_note = _text(payload_data.get("unsupported_assumption_note"))
    if unsupported_note:
        assumption_blocks.append(
            Paragraph(f"Unsupported-assumption note: {unsupported_note}")
        )
    sections.append(
        Section(heading=REQUIRED_SECTIONS[5], blocks=tuple(assumption_blocks))
    )

    # 7. Alternatives and scenarios (with premortem dispositions)
    alternatives = _as_dict(payload_data.get("alternatives"))
    alternative_blocks: list[Any] = []
    if alternatives.get("applicable") is True:
        drivers = [
            _text(driver)
            for driver in _as_list(alternatives.get("drivers"))
            if _text(driver)
        ]
        alternative_blocks.append(Paragraph("Drivers:"))
        alternative_blocks.append(
            Bullets(
                tuple(f"Driver: {driver}" for driver in drivers)
                or ("No drivers were provided.",)
            )
        )
        scenario_bullets: list[str] = []
        for raw in _as_list(alternatives.get("scenarios")):
            data = _as_dict(raw)
            name = _text(data.get("name")) or "Unnamed scenario"
            role = _text(data.get("role")) or "unspecified"
            description = _text(data.get("description"))
            line = f"Scenario ({role}): {name}"
            if description:
                line += f" — {description}"
            scenario_bullets.append(line)
        alternative_blocks.append(Paragraph("Named scenarios:"))
        alternative_blocks.append(
            Bullets(
                tuple(scenario_bullets) or ("No scenarios were provided.",)
            )
        )
        nightmare = _as_dict(alternatives.get("nightmare"))
        alternative_blocks.append(
            Paragraph(
                "Nightmare (kept separate from the ranked scenarios): "
                f"{_text(nightmare.get('name')) or 'Not provided.'} — "
                f"{_text(nightmare.get('description')) or 'Not provided.'}"
            )
        )
    else:
        explanation = (
            _text(alternatives.get("explanation"))
            or "Scenarios are not applicable to this question."
        )
        alternative_blocks.append(
            Paragraph(f"Scenarios not applicable: {explanation}")
        )
    premortem_bullets: list[str] = []
    for raw in _as_list(payload_data.get("premortem")):
        data = _as_dict(raw)
        disposition = _text(data.get("disposition")) or "unspecified"
        cause = _text(data.get("cause")) or "Not provided."
        reason = _text(data.get("reason")) or "Not provided."
        premortem_bullets.append(
            f"Premortem cause ({disposition}): {cause} — {reason}"
        )
    alternative_blocks.append(Paragraph("Premortem:"))
    alternative_blocks.append(
        Bullets(
            tuple(premortem_bullets)
            or ("No premortem causes were provided.",)
        )
    )
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[6],
            blocks=tuple(alternative_blocks),
        )
    )

    # 8. Indicators
    indicators = _as_dict(payload_data.get("indicators"))
    indicator_blocks: list[Any] = []
    if indicators.get("applicable") is True:
        indicator_blocks.append(
            Paragraph(
                "Indicators are observations for the reader and do not create "
                "automated future monitoring."
            )
        )
        explanation = _text(indicators.get("explanation"))
        if explanation:
            indicator_blocks.append(Paragraph(explanation))
        indicator_bullets: list[str] = []
        for index, raw in enumerate(_as_list(indicators.get("items")), 1):
            data = _as_dict(raw)
            indicator_bullets.append(
                f"{index}. {_text(data.get('indicator'))} — "
                f"Definition: {_text(data.get('definition'))} | "
                f"Threshold: {_text(data.get('threshold'))} | "
                f"Source: {_text(data.get('source'))} | "
                f"Review date: {_text(data.get('review_date'))} | "
                f"Discriminates: {_text(data.get('discriminates'))}"
            )
        indicator_blocks.append(
            Bullets(
                tuple(indicator_bullets)
                or ("No indicators were provided.",)
            )
        )
    else:
        explanation = (
            _text(indicators.get("explanation"))
            or "Indicators are not applicable to this question."
        )
        indicator_blocks.append(Paragraph(f"Indicators not applicable: {explanation}"))
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[7],
            blocks=tuple(indicator_blocks),
        )
    )

    # 9. What would change this judgment
    change_bullets: list[str] = []
    for raw in _as_list(payload_data.get("what_would_change")):
        data = _as_dict(raw)
        observable = _text(data.get("observable")) or "Not provided."
        date_value = _text(data.get("date")) or "undated"
        change_bullets.append(f"{date_value} — {observable}")
    if not change_bullets:
        change_bullets = ["No dated observables were provided."]
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[8],
            blocks=(Bullets(tuple(change_bullets)),),
        )
    )

    # 10. Gaps and collection requirements
    gap_bullets: list[str] = []
    for raw in _as_list(payload_data.get("gaps")):
        data = _as_dict(raw)
        gap_bullets.append(
            f"{_text(data.get('gap')) or 'Not provided.'} — "
            f"State: {_text(data.get('state')) or 'unspecified'} — "
            f"Where to seek: {_text(data.get('where')) or 'Not provided.'}"
        )
    for raw in assumptions:
        data = _as_dict(raw)
        if _text(data.get("status")) == "U":
            gap_bullets.append(
                "Collection requirement (unsupported assumption U): "
                f"{_text(data.get('assumption')) or 'Not provided.'} — "
                f"Falsifier: {_text(data.get('falsifier')) or 'Not provided.'}; "
                f"consequence if false: "
                f"{_text(data.get('if_false')) or 'Not provided.'}"
            )
    if not gap_bullets:
        gap_bullets = ["No gaps were provided."]
    gap_blocks: list[Any] = [Bullets(tuple(gap_bullets))]
    if unsupported_note and not any(
        _text(_as_dict(raw).get("status")) == "U" for raw in assumptions
    ):
        gap_blocks.append(
            Paragraph(f"No unsupported assumptions: {unsupported_note}")
        )
    sections.append(
        Section(heading=REQUIRED_SECTIONS[9], blocks=tuple(gap_blocks))
    )

    # 11. Confidence and caveats
    caveats = _as_dict(payload_data.get("confidence_caveats"))
    base_rate = _as_dict(payload_data.get("base_rate"))
    caveat_bullets = [
        f"Confidence: {confidence} — "
        f"{_text(caveats.get('confidence_basis')) or confidence_basis}",
        f"Probability note: {_text(caveats.get('probability_note'))}",
        f"Confidence basis: {_text(caveats.get('confidence_basis'))}",
        f"Limits: {_text(caveats.get('limits'))}",
        (
            "Base rate — reference class: "
            f"{_text(base_rate.get('reference_class'))} | rate: "
            f"{_text(base_rate.get('rate'))} | benchmark: "
            f"{_text(base_rate.get('benchmark'))}"
        ),
    ]
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[10],
            blocks=(
                Paragraph(f"Probability: {probability}"),
                Bullets(_compact(caveat_bullets)),
            ),
        )
    )

    # 12. Sources — resolved only from cited supplied evidence.
    cited_ids: list[str] = []
    for raw in _as_list(evidence_obj.get("items")):
        data = _as_dict(raw)
        evidence_id = _text(data.get("evidence_id"))
        if evidence_id and evidence_id in by_id and evidence_id not in cited_ids:
            cited_ids.append(evidence_id)
    sources: list[Source] = []
    source_bullets: list[str] = []
    seen_urls: set[str] = set()
    for evidence_id in cited_ids:
        item = by_id[evidence_id]
        url = item.url or ""
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        title = item.title or url or "Untitled"
        publisher = item.publisher or "unknown publisher"
        date_value = item.date or "undated"
        source_type = canonical_source_type(item)
        sources.append(
            Source(
                title=title,
                url=url,
                publisher=item.publisher,
                date=date_value,
                source_type=source_type,
            )
        )
        source_bullets.append(
            f"{title} — {url} — {publisher}, {date_value} — {source_type}"
        )
    if not source_bullets:
        source_bullets = ["No sources were cited."]
    sections.append(
        Section(
            heading=REQUIRED_SECTIONS[11],
            blocks=(Bullets(tuple(source_bullets)),),
            sources=tuple(sources),
        )
    )

    return Document(
        headline=_theme_title(theme),
        kicker=_kicker(interest_name, run_date, rapid),
        deck=_theme_description(theme),
        sections=tuple(sections),
        footer_note=compose.footer_note(interest_name),
        notes=_notes(rapid),
    )


def _disclosure_document(
    *,
    theme: Any,
    interest_name: str,
    run_date: str,
    rapid: bool,
    deck: str,
    section_explanations: dict[str, tuple[Any, ...]],
) -> Document:
    sections: list[Section] = []
    for heading in REQUIRED_SECTIONS:
        blocks = section_explanations.get(heading)
        if blocks is None:
            blocks = (
                Paragraph(
                    "No content has been fabricated for this section because the "
                    "assessment was not produced."
                ),
            )
        sections.append(Section(heading=heading, blocks=tuple(blocks)))
    return Document(
        headline=_theme_title(theme),
        kicker=_kicker(interest_name, run_date, rapid),
        deck=deck,
        sections=tuple(sections),
        footer_note=compose.footer_note(interest_name),
        notes=_notes(rapid),
    )


def failure_document(
    errors: list[str],
    *,
    theme: dict[str, Any],
    interest_name: str,
    run_date: str,
    rapid: bool = False,
) -> Document:
    """Explicit no-compliant-assessment disclosure; never invents content."""
    error_list = [
        str(error).strip()
        for error in (errors or [])
        if str(error).strip()
    ] or ["validation failed for an unspecified reason"]
    common = (
        "No compliant intelligence assessment was produced for this theme, "
        "and no content has been fabricated."
    )
    explanations: dict[str, tuple[Any, ...]] = {}
    bottom_blocks: list[Any] = [
        Paragraph(common),
        Paragraph("Validation errors:"),
        Bullets(tuple(error_list)),
    ]
    explanations[REQUIRED_SECTIONS[0]] = tuple(bottom_blocks)
    for heading in REQUIRED_SECTIONS[1:]:
        if heading == "Sources":
            explanations[heading] = (
                Paragraph(
                    "No compliant intelligence assessment was produced; no "
                    "sources are listed and no source has been fabricated."
                ),
            )
        else:
            explanations[heading] = (
                Paragraph(
                    f"{common} The '{heading}' section is not populated "
                    "because validation failed; nothing has been invented to "
                    "fill it."
                ),
            )
    return _disclosure_document(
        theme=theme,
        interest_name=interest_name,
        run_date=run_date,
        rapid=rapid,
        deck="No compliant intelligence assessment was produced.",
        section_explanations=explanations,
    )


def no_evidence_document(
    *,
    theme: dict[str, Any],
    interest_name: str,
    run_date: str,
    rapid: bool = False,
) -> Document:
    """Explicit no-evidence disclosure: all sections, no fabrication, no LLM."""
    no_evidence = (
        "No estimate — no current-run evidence was available for this theme."
    )
    explanations: dict[str, tuple[Any, ...]] = {}
    explanations[REQUIRED_SECTIONS[0]] = (Paragraph(no_evidence),)
    for heading in REQUIRED_SECTIONS[1:]:
        if heading == "Sources":
            explanation = (
                "No sources are listed because no current-run evidence was "
                "available for this theme; no source has been fabricated."
            )
        else:
            explanation = (
                f"The '{heading}' section is not populated: no current-run "
                "evidence was available for this theme, and no content has "
                "been fabricated."
            )
        explanations[heading] = (Paragraph(explanation),)
    return _disclosure_document(
        theme=theme,
        interest_name=interest_name,
        run_date=run_date,
        rapid=rapid,
        deck=no_evidence,
        section_explanations=explanations,
    )
