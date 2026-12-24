"""Prompts for the one-time per-theme intelligence-analysis deliverable.

The system prompt encodes the established intelligence-analysis procedure
(full twelve-section report, competing hypotheses / ACH, assumptions,
premortem, scenarios and indicators, calibration, refusal rules, and strict
traceability to the current-run evidence). The user prompt supplies the
theme, its current-run evidence items with stable IDs, the editorial scope
guidance, and the exact JSON schema the validator enforces.
"""

# version: 0.1.0

from __future__ import annotations

import json
from typing import Any

from newspipeline import scopes

RAPID_LABEL = "Rapid assessment, unverified"

REQUIRED_SECTIONS = (
    "Bottom line",
    "The question",
    "Key judgments",
    "Evidence base",
    "Competing hypotheses",
    "Assumptions",
    "Alternatives and scenarios",
    "Indicators",
    "What would change this judgment",
    "Gaps and collection requirements",
    "Confidence and caveats",
    "Sources",
)

_JSON_SCHEMA = """{
  "bottom_line": {
    "judgment": "one-sentence or short judgment",
    "probability": "number or narrow band with % (e.g. 75% or 70-80% band), or 'No estimate — missing discriminator: ...'",
    "confidence": "High | Moderate | Low",
    "confidence_basis": "why this confidence level"
  },
  "question": {
    "question": "the question answered for this theme",
    "resolution_criteria": "entity, threshold, time frame, what counts as yes",
    "resolution_criteria_note": "explicit explanation when resolution criteria are not applicable; otherwise empty",
    "awareness": "the awareness or decision this assessment informs",
    "estimative": true,
    "cloud_like": false,
    "unfalsifiable": false,
    "insider_concealed": false,
    "horizon_years": 1,
    "refusal_test_failed": "empty unless a refusal flag applies; then name the failed test and missing discriminator"
  },
  "key_judgments": [
    {"text": "judgment text", "probability": "number/band or justified 'No estimate — missing discriminator: ...'"}
  ],
  "evidence": {
    "items": [
      {
        "evidence_id": "A1",
        "item": "what the current-run item is",
        "reliability_access": "reliability and access assessment",
        "supports": "what it supports",
        "rules_out": "what it rules out"
      }
    ],
    "strongest": "name the strongest evidence item(s) and why",
    "thinnest": "name the thinnest evidence item(s) and why"
  },
  "competing_hypotheses": {
    "hypotheses": [
      {
        "id": "H1",
        "text": "mutually exclusive hypothesis",
        "kind": "primary | alternative | null_no_change | deception",
        "rank": 1,
        "status": "retained | rejected",
        "rejection_reason": "required when rejected; otherwise empty",
        "matrix": {"A1": "C | I | NA"}
      }
    ],
    "deception_not_applicable_reason": "non-empty justification when no deception hypothesis is included",
    "ranking": "least-inconsistent ranking written as a sentence"
  },
  "assumptions": [
    {
      "assumption": "load-bearing assumption",
      "status": "S | C | U",
      "if_false": "what the judgment becomes if false",
      "falsifier": "observable falsifier"
    }
  ],
  "unsupported_assumption_note": "non-empty justification when no U assumption exists; otherwise empty",
  "premortem": [
    {
      "cause": "how the judgment could prove wrong",
      "disposition": "accepted | mitigated | rejected",
      "reason": "why that disposition"
    }
  ],
  "alternatives": {
    "applicable": true,
    "explanation": "non-empty when applicable is false",
    "drivers": ["driver 1", "driver 2", "driver 3"],
    "scenarios": [
      {"name": "unique scenario name", "role": "mainline", "description": "..."},
      {"name": "unique scenario name", "role": "downside", "description": "..."},
      {"name": "unique scenario name", "role": "upside", "description": "..."},
      {"name": "unique scenario name", "role": "frame_break", "description": "..."}
    ],
    "nightmare": {
      "name": "distinct name, never one of the four ranked scenarios",
      "description": "clearly separated nightmare case"
    }
  },
  "indicators": {
    "applicable": true,
    "explanation": "non-empty when not applicable or non-estimative",
    "items": [
      {
        "indicator": "observable indicator",
        "definition": "definition",
        "threshold": "threshold",
        "source": "where to observe it",
        "review_date": "YYYY-MM-DD",
        "discriminates": "which scenario(s) it discriminates"
      }
    ]
  },
  "what_would_change": [
    {"observable": "dated observable", "date": "YYYY-MM-DD"}
  ],
  "gaps": [
    {
      "gap": "missing evidence",
      "state": "not_happening | unobservable | concealed | never_sought",
      "where": "where it could be sought"
    }
  ],
  "confidence_caveats": {
    "probability_note": "note on probability, kept separate from confidence",
    "confidence_basis": "basis for confidence",
    "limits": "limits of this product"
  },
  "base_rate": {
    "reference_class": "reference class, or a statement that no usable class exists",
    "rate": "frequency in percentage form, or a bound/justification with a lower-confidence statement",
    "benchmark": "benchmark the estimate beats (no-change, recent rate of change, or consensus)"
  }
}"""

INTELLIGENCE_SYSTEM = (
    "You are an expert structured-intelligence analyst producing a one-time "
    "intelligence assessment for a single current-run news theme. Follow the "
    "established intelligence-analysis procedure. You respond with strict JSON "
    "only: no prose before or after, no markdown, no code fences.\n\n"
    "Required report sections, in this order (keep every section, with an "
    "explicit explanation when it does not apply):\n"
    "1. Bottom line: judgment, probability or an explicit \"No estimate\", and "
    "confidence (High, Moderate, or Low) with its basis. Probability and "
    "confidence are different quantities and are never merged.\n"
    "2. The question: the question answered, resolution criteria where "
    "applicable (or an explicit explanation if not applicable), and the "
    "awareness it provides.\n"
    "3. Key judgments: three to five judgments, each with a probability, narrow "
    "band, or justified refusal to estimate.\n"
    "4. Evidence base: current-run evidence items with ID, source, date, "
    "reliability/access, what each supports, and what each rules out; name the "
    "strongest and thinnest evidence.\n"
    "5. Competing hypotheses: at least three mutually exclusive hypotheses, "
    "including a null/no-change case and a deception case when evidence could "
    "have been manufactured (otherwise give a written "
    "deception_not_applicable_reason); an ACH comparison matrix marking every "
    "supplied evidence item C (consistent), I (inconsistent), or NA; "
    "diagnosticity; least-inconsistent ranking; reasons for every rejection; "
    "rejected hypotheses retained; at least one non-diagnostic evidence item "
    "identified. Evidence consistent with every hypothesis is not "
    "discriminating support.\n"
    "6. Assumptions: supported (S), contested (C), or unsupported (U) status; "
    "consequence if false; non-empty falsifier. Unsupported assumptions become "
    "collection requirements; if no U assumption exists, write a justification "
    "in unsupported_assumption_note.\n"
    "7. Alternatives and scenarios: for estimative questions, three to five "
    "drivers and four named scenarios covering mainline, downside, upside, and "
    "frame_break; the nightmare case is clearly separated from the ranked "
    "scenarios. Include a premortem of causes with accepted, mitigated, or "
    "rejected dispositions and a reason for each.\n"
    "8. Indicators: five to nine observable indicators with definition, "
    "threshold, source, review date (YYYY-MM-DD), and the scenario each "
    "discriminates. They are observations for the reader, not automated future "
    "monitoring. For non-estimative questions mark not applicable with a "
    "non-empty explanation.\n"
    "9. What would change this judgment: dated, observable falsifiers.\n"
    "10. Gaps and collection requirements: missing evidence, its state "
    "(not_happening, unobservable, concealed, or never_sought), and where it "
    "could be sought.\n"
    "11. Confidence and caveats: probability kept separate from confidence, "
    "the basis for confidence, the limits of the product, and the base rate / "
    "reference class and benchmark. State base rates and reference classes "
    "first, and multiply chains of necessary events honestly rather than "
    "treating a conjunction as its strongest link.\n"
    "12. Sources: every source with date and type, resolved only from cited "
    "current-run evidence.\n\n"
    "Rules:\n"
    "- Use only the supplied current-run evidence items (IDs A1..An). Do not "
    "invent sources, URLs, quotations, numbers, probabilities, gaps, or facts. "
    "Model-supplied source lists are ignored; sources are resolved from cited "
    "evidence IDs.\n"
    "- Quotations must appear verbatim in the supplied evidence. Numbers must be "
    "traceable to supplied evidence or be dates/years; never invent figures.\n"
    "- Social posts are not evidence inputs in Phase 1.\n"
    "- Do not manufacture point estimates for cloud-like, unfalsifiable, "
    "insider-concealed, or beyond-five-year-horizon questions. Set the matching "
    "question flags true, put the failed test and missing discriminator in "
    "refusal_test_failed, and use \"No estimate — missing discriminator: ...\" "
    "for the bottom line and every key judgment. No point estimates on such "
    "questions.\n"
    "- A probability must be a number or narrow band with % (for example "
    "\"75%\" or \"70–80% band\") or start with \"No estimate\" followed by a "
    "non-empty reason. Never put the word confidence inside a probability "
    "string.\n"
    "- A one-time assessment never creates recurring monitoring or scheduled "
    "reassessment.\n"
    "- Label same-day rapid products exactly \"Rapid assessment, unverified\" "
    "when the five-habit rapid same-day check is used; a full assessment does "
    "not carry that label.\n"
    "- Answer with strict JSON only matching this exact schema:\n"
    + _JSON_SCHEMA
)

RAPID_SYSTEM = (
    INTELLIGENCE_SYSTEM
    + "\n\nRapid same-day check: this is a same-day rapid product. Run the "
    "five-habit rapid check — key assumptions, alternative explanations, "
    "inconsistent data, key drivers, and context — and label the assessment "
    "exactly \"Rapid assessment, unverified\". The label is mandatory for this "
    "rapid product. Use the same strict JSON schema and every validation rule."
)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _is_social_label(value: str) -> bool:
    lowered = value.strip().lower()
    if not lowered:
        return False
    return lowered in {"x", "youtube"} or lowered.startswith(
        ("x:", "x_", "youtube:", "youtube_")
    ) or "youtube" in lowered


def _prompt_source_type(item: Any) -> str:
    """Format an evidence item's factual source type for the prompt."""
    meta = getattr(item, "source_meta", None)
    if isinstance(meta, str):
        try:
            meta = json.loads(meta) if meta.strip() else {}
        except (TypeError, ValueError):
            meta = {}
    if not isinstance(meta, dict):
        meta = {}
    content_type = _text(meta.get("content_type"))
    status = _text(meta.get("status"))
    if _is_social_label(content_type):
        content_type = ""
    if _is_social_label(status):
        status = ""
    if content_type and status:
        return f"{content_type} ({status})"
    if content_type or status:
        return content_type or status
    fallback = _text(getattr(item, "source_type", ""))
    if _is_social_label(fallback):
        fallback = ""
    return fallback or "unspecified"


def _evidence_block(item: Any) -> str:
    meta = getattr(item, "source_meta", None)
    if isinstance(meta, str):
        try:
            meta = json.loads(meta) if meta.strip() else {}
        except (TypeError, ValueError):
            meta = {}
    meta_text = (
        json.dumps(meta, ensure_ascii=False, sort_keys=True)
        if isinstance(meta, dict) and meta
        else "unspecified"
    )
    content = str(getattr(item, "content", "") or "")[:2000]
    return "\n".join(
        (
            f"[{getattr(item, 'id', '')}]",
            f"Title: {getattr(item, 'title', '')}",
            f"URL: {getattr(item, 'url', '')}",
            f"Publisher: {getattr(item, 'publisher', '')}",
            f"Date: {getattr(item, 'date', '')}",
            f"Source type: {_prompt_source_type(item)}",
            f"Source metadata: {meta_text}",
            f"Content: {content}",
        )
    )


def build_user_prompt(
    theme: dict[str, Any],
    evidence: list[Any],
    interest: dict[str, Any],
    rapid: bool = False,
) -> str:
    """Build the user message for one theme's intelligence analysis."""
    theme_data = theme if isinstance(theme, dict) else {}
    interest_data = interest if isinstance(interest, dict) else {}
    title = _text(theme_data.get("title"))
    description = _text(theme_data.get("description"))
    guidance = ""
    if interest_data:
        guidance = _text(scopes.guidance_for(interest_data, "intelligence"))
        if not guidance:
            scope = _text(interest_data.get("editorial_scope"))
            if scope:
                guidance = f"Editorial scope: {scope}."

    parts = [
        "Produce a one-time intelligence analysis for this current-run theme.",
        f"Theme title: {title}",
        f"Theme description: {description}",
    ]
    name = _text(interest_data.get("name"))
    if name:
        parts.append(f"Interest: {name}")
    if guidance:
        parts.append(guidance)
    if rapid:
        parts.append(
            "Rapid same-day product: apply the five-habit rapid check and label "
            f"the assessment exactly \"{RAPID_LABEL}\"."
        )
    parts.append("Use only these current-run evidence items. Do not invent sources.")
    parts.append("")
    items = list(evidence or [])
    if items:
        for item in items:
            parts.append(_evidence_block(item))
            parts.append("")
    else:
        parts.append("Current-run evidence: none supplied.")
        parts.append("")
    parts.append(
        "Return strict JSON only matching this exact schema:\n" + _JSON_SCHEMA
    )
    return "\n".join(parts)


def build_messages(
    theme: dict[str, Any],
    evidence: list[Any],
    interest: dict[str, Any],
    rapid: bool = False,
) -> list[dict[str, str]]:
    """Build the system + user messages for one intelligence analysis."""
    return [
        {
            "role": "system",
            "content": RAPID_SYSTEM if rapid else INTELLIGENCE_SYSTEM,
        },
        {
            "role": "user",
            "content": build_user_prompt(theme, evidence, interest, rapid=rapid),
        },
    ]
