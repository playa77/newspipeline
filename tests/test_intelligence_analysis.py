"""One-time per-theme intelligence analysis: prompts, validation, documents, pipeline.

Every test is hermetic: an isolated Store, in-memory evidence, and a fake LLM.
"""

# version: 0.1.3

from __future__ import annotations

import asyncio
import copy
import json

import pytest

from newspipeline import compose, intelligence, prompts_intelligence
from newspipeline.document import Bullets, Document, Paragraph
from newspipeline.pipeline import Pipeline


class _FakeLLM:
    """Fake LLM capturing messages and returning queued responses."""

    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.calls = []

    async def chat_completion(self, **kwargs):
        self.calls.append(kwargs["messages"])
        if self.error is not None:
            raise self.error
        if self.responses:
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return json.dumps(VALID_PAYLOAD)

    async def close(self):
        pass


def _evidence():
    return [
        intelligence.EvidenceItem(
            id="A1",
            article_id=1,
            title="Grid operator statement",
            url="https://evidence.test/a1",
            publisher="Fixture Wire",
            date="2026-08-08",
            source_type="news_reporting",
            content=(
                "The grid operator said storage capacity rose by 12 percent in "
                "July 2026."
            ),
            source_meta={"content_type": "news_reporting", "status": "commercial"},
        ),
        intelligence.EvidenceItem(
            id="A2",
            article_id=2,
            title="Ministry policy note",
            url="https://evidence.test/a2",
            publisher="Fixture Ministry",
            date="2026-08-08",
            source_type="official_statement",
            content=(
                "The ministry announced a storage subsidy review for autumn 2026 "
                "and said no decision has been made."
            ),
            source_meta={"content_type": "official_statement", "status": "official"},
        ),
    ]


def _valid_payload():
    return {
        "bottom_line": {
            "judgment": (
                "Storage investment is likely to accelerate before the autumn 2026 "
                "review."
            ),
            "probability": "70–80% band",
            "confidence": "Moderate",
            "confidence_basis": (
                "Two current-run items agree on capacity growth, but neither "
                "states subsidy terms."
            ),
        },
        "question": {
            "question": (
                "Will storage investment accelerate before the autumn 2026 "
                "subsidy review?"
            ),
            "resolution_criteria": (
                "Yes if the ministry publishes subsidy terms before the review."
            ),
            "resolution_criteria_note": "",
            "awareness": (
                "Informs whether to expect new storage project announcements "
                "this year."
            ),
            "estimative": True,
            "cloud_like": False,
            "unfalsifiable": False,
            "insider_concealed": False,
            "horizon_years": 1,
            "refusal_test_failed": "",
        },
        "key_judgments": [
            {
                "text": "Storage capacity growth will continue through 2026.",
                "probability": "70–80% band",
            },
            {
                "text": "The ministry will publish subsidy terms before the review.",
                "probability": "60%",
            },
            {
                "text": (
                    "Investment decisions will remain cautious until terms are "
                    "clear."
                ),
                "probability": "55–65% band",
            },
        ],
        "evidence": {
            "items": [
                {
                    "evidence_id": "A1",
                    "item": "Grid operator statement on July capacity",
                    "reliability_access": (
                        "Commercial reporting with direct access to the operator "
                        "statement."
                    ),
                    "supports": (
                        "Capacity growth supports continued investment momentum."
                    ),
                    "rules_out": "Rules out flat capacity in July.",
                },
                {
                    "evidence_id": "A2",
                    "item": "Ministry policy note on the subsidy review",
                    "reliability_access": "Official statement published directly.",
                    "supports": "Confirms a review is scheduled for autumn 2026.",
                    "rules_out": "Rules out an immediate subsidy decision.",
                },
            ],
            "strongest": "A2, the official statement fixing the review timing.",
            "thinnest": "A1, a single commercial report on capacity growth.",
        },
        "competing_hypotheses": {
            "hypotheses": [
                {
                    "id": "H1",
                    "text": (
                        "Investment accelerates because capacity growth and "
                        "review timing align."
                    ),
                    "kind": "primary",
                    "rank": 1,
                    "status": "retained",
                    "rejection_reason": "",
                    "matrix": {"A1": "C", "A2": "I"},
                },
                {
                    "id": "H2",
                    "text": "Investment stalls until subsidy terms are published.",
                    "kind": "alternative",
                    "rank": 2,
                    "status": "rejected",
                    "rejection_reason": (
                        "Capacity growth already reported in July contradicts a "
                        "full stall."
                    ),
                    "matrix": {"A1": "C", "A2": "I"},
                },
                {
                    "id": "H3",
                    "text": "No material change in investment activity.",
                    "kind": "null_no_change",
                    "rank": 3,
                    "status": "rejected",
                    "rejection_reason": (
                        "The reported capacity growth is inconsistent with no change."
                    ),
                    "matrix": {"A1": "C", "A2": "I"},
                },
                {
                    "id": "H4",
                    "text": (
                        "The statements were manufactured to influence the "
                        "subsidy debate."
                    ),
                    "kind": "deception",
                    "rank": 4,
                    "status": "retained",
                    "rejection_reason": "",
                    "matrix": {"A1": "C", "A2": "I"},
                },
            ],
            "deception_not_applicable_reason": "",
            "ranking": (
                "H1 ranks first by least inconsistency; H4 remains a "
                "low-confidence deception alternative."
            ),
        },
        "assumptions": [
            {
                "assumption": "Storage demand remains steady.",
                "status": "S",
                "if_false": "The investment case weakens.",
                "falsifier": "Quarterly demand figures show a decline.",
            },
            {
                "assumption": "Subsidy terms arrive before the review.",
                "status": "C",
                "if_false": "The timeline slips.",
                "falsifier": "The ministry announces a delay.",
            },
            {
                "assumption": "Grid connection queues do not worsen.",
                "status": "U",
                "if_false": "Projects stall despite demand.",
                "falsifier": "The operator reports longer connection queues.",
            },
        ],
        "unsupported_assumption_note": "",
        "premortem": [
            {
                "cause": "The ministry delays the review.",
                "disposition": "mitigated",
                "reason": "The dated observable tracks the review date.",
            },
            {
                "cause": "Capacity figures are revised downward.",
                "disposition": "accepted",
                "reason": "A single commercial report is thin evidence.",
            },
            {
                "cause": "Deception is exposed later.",
                "disposition": "rejected",
                "reason": "No current-run evidence suggests fabrication.",
            },
        ],
        "alternatives": {
            "applicable": True,
            "explanation": "",
            "drivers": [
                "Ministry review timing",
                "Grid connection capacity",
                "Investor financing conditions",
            ],
            "scenarios": [
                {
                    "name": "Timely review",
                    "role": "mainline",
                    "description": (
                        "Terms arrive before the review and investment continues."
                    ),
                },
                {
                    "name": "Delayed terms",
                    "role": "downside",
                    "description": "The review slips and projects wait.",
                },
                {
                    "name": "Faster approvals",
                    "role": "upside",
                    "description": "Terms arrive early and accelerate projects.",
                },
                {
                    "name": "Connection bottleneck",
                    "role": "frame_break",
                    "description": (
                        "Grid queues, not subsidy terms, determine the outcome."
                    ),
                },
            ],
            "nightmare": {
                "name": "Simultaneous delay and bottleneck",
                "description": (
                    "The review slips while connection queues lengthen, "
                    "freezing projects."
                ),
            },
        },
        "indicators": {
            "applicable": True,
            "explanation": "",
            "items": [
                {
                    "indicator": "Subsidy publication",
                    "definition": "Ministry publishes formal terms.",
                    "threshold": "Any published terms document",
                    "source": "Fixture Ministry",
                    "review_date": "2026-10-01",
                    "discriminates": "mainline vs downside",
                },
                {
                    "indicator": "Capacity growth",
                    "definition": "Monthly storage capacity addition.",
                    "threshold": "Above the July reported level",
                    "source": "Fixture Wire",
                    "review_date": "2026-10-01",
                    "discriminates": "upside vs null",
                },
                {
                    "indicator": "Grid queue length",
                    "definition": "Projects waiting for connection.",
                    "threshold": "Increase over the July baseline",
                    "source": "Grid operator",
                    "review_date": "2026-10-15",
                    "discriminates": "frame_break vs mainline",
                },
                {
                    "indicator": "Review calendar",
                    "definition": "Published review date.",
                    "threshold": "Date moves later than autumn 2026",
                    "source": "Fixture Ministry",
                    "review_date": "2026-09-15",
                    "discriminates": "downside vs mainline",
                },
                {
                    "indicator": "Financing announcements",
                    "definition": "New storage financing deals.",
                    "threshold": "At least one announced deal",
                    "source": "Fixture Wire",
                    "review_date": "2026-11-01",
                    "discriminates": "upside vs downside",
                },
            ],
        },
        "what_would_change": [
            {
                "observable": "The ministry announces a delayed review.",
                "date": "2026-09-15",
            },
            {
                "observable": (
                    "The grid operator reports longer connection queues."
                ),
                "date": "2026-10-15",
            },
        ],
        "gaps": [
            {
                "gap": "No subsidy term details are public.",
                "state": "not_happening",
                "where": "Ministry publications",
            },
            {
                "gap": "Grid queue data is not published monthly.",
                "state": "never_sought",
                "where": "Grid operator disclosure",
            },
        ],
        "confidence_caveats": {
            "probability_note": (
                "The band reflects only two current-run evidence items."
            ),
            "confidence_basis": (
                "Moderate confidence from one official and one commercial report."
            ),
            "limits": (
                "This is a one-time assessment and does not create recurring "
                "monitoring."
            ),
        },
        "base_rate": {
            "reference_class": "Scheduled subsidy reviews that publish terms on time",
            "rate": "60%",
            "benchmark": "No-change baseline of no new subsidy terms",
        },
    }


VALID_PAYLOAD = _valid_payload()


def _insert_article(
    store,
    run_id,
    *,
    url,
    title="Article title",
    feed="Fixture Wire",
    content="Article body",
    published="Sat, 08 Aug 2026 06:00:00 +0000",
    source_meta=None,
):
    meta = json.dumps(source_meta) if isinstance(source_meta, dict) else source_meta
    store.insert_article(
        run_id=run_id,
        feed_name=feed,
        url=url,
        title=title,
        author=None,
        published_at=published,
        excerpt="Excerpt",
        content=content,
        content_status="full",
        source_meta=meta,
    )


def _interest(name="Fixture Interest", **overrides):
    interest = {
        "name": name,
        "editorial_scope": "Fixture scope",
        "enable_intelligence_analysis": True,
        "intelligence_rapid_check": False,
    }
    interest.update(overrides)
    return interest


def _pipeline(store):
    return Pipeline(
        store=store,
        settings={"global": {"models": {"analysis": ""}}},
        api_key="fixture-key",
    )


def _seed_run(
    store,
    *,
    interest_name="Fixture Interest",
    articles=True,
    url_prefix="https://current.test",
    themes=(("Storage subsidy review", "Ministry reviews storage subsidies.", (1, 2)),),
):
    run_id = store.create_run(interest_name)["id"]
    if articles:
        _insert_article(
            store,
            run_id,
            url=f"{url_prefix}/a1",
            title="Grid operator statement",
            feed="Fixture Wire",
            content="Storage capacity rose by 12 percent in July 2026.",
            source_meta={"content_type": "news_reporting", "status": "commercial"},
        )
        _insert_article(
            store,
            run_id,
            url=f"{url_prefix}/a2",
            title="Ministry policy note",
            feed="Fixture Ministry",
            content=(
                "The ministry announced a storage subsidy review for autumn 2026."
            ),
            source_meta={"content_type": "official_statement", "status": "official"},
        )
    created = []
    for order, (title, description, indices) in enumerate(themes):
        created.append(
            store.insert_theme(
                run_id=run_id,
                title=title,
                description=description,
                source_article_ids=list(indices),
                order_index=order,
            )
        )
    return run_id, created


def _saved_document(store, theme_id):
    row = store.get_deliverable(theme_id, "intelligence_analysis")
    assert row is not None
    data = json.loads(row["content"])
    return data, Document.from_dict(data)


def _section_text(data, heading):
    for section in data["sections"]:
        if section["heading"] == heading:
            return " ".join(section.get("paragraphs") or []) + " " + " ".join(
                section.get("bullets") or []
            )
    raise AssertionError(f"missing section {heading!r}")


def _all_text(data):
    return " ".join(_section_text(data, section["heading"]) for section in data["sections"])


def _single_mutation(mutator):
    payload = copy.deepcopy(VALID_PAYLOAD)
    mutator(payload)
    return payload


def test_prompt_contains_established_procedure_and_rapid_variant():
    assert prompts_intelligence.REQUIRED_SECTIONS == (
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
    for marker in (
        "Competing hypotheses",
        "ACH",
        "null/no-change",
        "deception",
        "No estimate",
        "premortem",
        "base rate",
        "Key judgments",
        "Indicators",
        "Rapid assessment, unverified",
    ):
        assert marker in prompts_intelligence.INTELLIGENCE_SYSTEM

    rapid = prompts_intelligence.RAPID_SYSTEM
    assert "five-habit" in rapid
    assert "same-day" in rapid
    assert "Rapid assessment, unverified" in rapid
    assert '"bottom_line"' in rapid

    theme = {
        "title": "Storage subsidy review",
        "description": "Ministry reviews storage subsidies.",
    }
    interest = _interest(editorial_scope="Climate policy")
    prompt = prompts_intelligence.build_user_prompt(theme, _evidence(), interest)
    assert "Storage subsidy review" in prompt
    assert "Ministry reviews storage subsidies." in prompt
    assert "Editorial scope: Climate policy." in prompt
    assert "Use only these current-run evidence items. Do not invent sources." in prompt
    assert "[A1]" in prompt and "[A2]" in prompt
    assert "https://evidence.test/a1" in prompt
    assert "news_reporting" in prompt and "commercial" in prompt
    assert "official_statement" in prompt and "official" in prompt
    assert '"competing_hypotheses"' in prompt
    assert '"bottom_line"' in prompt
    assert '"question"' in prompt

    known = prompts_intelligence.build_user_prompt(
        theme, _evidence(), _interest(editorial_scope="geopolitics")
    )
    assert "Editorial scope: geopolitics." in known

    long_item = intelligence.EvidenceItem(
        id="A1",
        article_id=1,
        title="Long item",
        url="https://evidence.test/long",
        publisher="Fixture Wire",
        date="2026-08-08",
        source_type="news_reporting",
        content="START_MARKER " + "x" * 2100 + " TAIL_MARKER",
        source_meta={},
    )
    long_prompt = prompts_intelligence.build_user_prompt(theme, [long_item], interest)
    assert "START_MARKER" in long_prompt
    assert "TAIL_MARKER" not in long_prompt

    normal = prompts_intelligence.build_messages(theme, _evidence(), interest)
    rapid_messages = prompts_intelligence.build_messages(
        theme, _evidence(), interest, rapid=True
    )
    assert normal[0]["role"] == "system" and normal[1]["role"] == "user"
    assert normal[0]["content"] == prompts_intelligence.INTELLIGENCE_SYSTEM
    assert rapid_messages[0]["content"] == prompts_intelligence.RAPID_SYSTEM
    assert "Rapid assessment, unverified" in rapid_messages[1]["content"]


def test_valid_payload_composes_all_twelve_sections_in_order():
    evidence = _evidence()
    assert intelligence.validate_analysis(VALID_PAYLOAD, evidence) == []

    theme = {
        "title": "Storage subsidy review",
        "description": "Ministry reviews storage subsidies.",
    }
    doc = intelligence.analysis_document(
        VALID_PAYLOAD,
        evidence,
        theme=theme,
        interest_name="Fixture Interest",
        run_date="2026-08-08",
    )
    assert tuple(section.heading for section in doc.sections) == (
        prompts_intelligence.REQUIRED_SECTIONS
    )
    for section in doc.sections:
        assert section.blocks
        blocks_text = " ".join(
            block.text if isinstance(block, Paragraph) else " ".join(block.items)
            for block in section.blocks
        )
        assert blocks_text.strip()
    assert doc.headline == "Storage subsidy review"
    assert doc.kicker == "Fixture Interest · Intelligence analysis · 2026-08-08"
    assert doc.footer_note == compose.footer_note("Fixture Interest")
    assert "Rapid assessment, unverified" not in doc.to_markdown()

    data = doc.to_dict()
    evidence_section = _section_text(data, "Evidence base")
    assert "A1" in evidence_section and "A2" in evidence_section
    assert "Grid operator statement" in evidence_section
    assert "Fixture Wire" in evidence_section
    assert "Fixture Ministry" in evidence_section
    assert "news_reporting (commercial)" in evidence_section
    assert "official_statement (official)" in evidence_section
    assert "Reliability/access" in evidence_section
    assert "Supports:" in evidence_section and "Rules out:" in evidence_section
    assert "Strongest evidence" in evidence_section
    assert "Thinnest evidence" in evidence_section

    competing = _section_text(data, "Competing hypotheses")
    for token in (
        "H1", "H2", "H3", "H4",
        "null_no_change", "deception",
        "Ranking", "ACH", "non-diagnostic",
    ):
        assert token.lower() in competing.lower()
    assert "rejected" in competing.lower()
    assert "Capacity growth already reported" in competing

    assumptions = _section_text(data, "Assumptions")
    for token in ("[S]", "[C]", "[U]", "If false:", "Falsifier:"):
        assert token in assumptions

    alternatives = _section_text(data, "Alternatives and scenarios")
    for token in (
        "Ministry review timing",
        "Timely review", "Delayed terms", "Faster approvals",
        "Connection bottleneck", "Nightmare", "Simultaneous delay and bottleneck",
        "Premortem cause (accepted)", "Premortem cause (mitigated)",
        "Premortem cause (rejected)",
    ):
        assert token in alternatives

    indicators = _section_text(data, "Indicators")
    for token in (
        "Subsidy publication", "Definition:", "Threshold:", "Source:",
        "Review date: 2026-10-01", "Discriminates:",
    ):
        assert token in indicators

    change = _section_text(data, "What would change this judgment")
    assert "2026-09-15" in change
    assert "The ministry announces a delayed review." in change

    gaps = _section_text(data, "Gaps and collection requirements")
    assert "State: not_happening" in gaps
    assert "State: never_sought" in gaps
    assert "Collection requirement (unsupported assumption U)" in gaps
    assert "Grid connection queues do not worsen." in gaps

    caveats = _section_text(data, "Confidence and caveats")
    assert "Probability: 70–80% band" in caveats
    assert "Confidence: Moderate" in caveats
    assert "Probability note:" in caveats
    assert "Limits:" in caveats
    assert "Base rate" in caveats
    assert "benchmark" in caveats.lower()

    sources_section = doc.sections[-1]
    assert sources_section.heading == "Sources"
    assert [source.url for source in sources_section.sources] == [
        "https://evidence.test/a1",
        "https://evidence.test/a2",
    ]
    for source in sources_section.sources:
        assert source.date and source.source_type
    sources_text = _section_text(data, "Sources")
    assert "2026-08-08" in sources_text
    assert "news_reporting (commercial)" in sources_text
    assert "official_statement (official)" in sources_text

    assert intelligence.canonical_source_type(evidence[0]) == (
        "news_reporting (commercial)"
    )
    assert intelligence.canonical_source_type(evidence[1]) == (
        "official_statement (official)"
    )
    bare = intelligence.EvidenceItem(
        id="A1", article_id=1, title="Bare", url="https://bare.test/x",
        publisher="", date="", source_type="", content="", source_meta={},
    )
    assert intelligence.canonical_source_type(bare) == "unspecified"


def test_probability_rules_and_confidence_separation():
    assert intelligence.has_valid_probability("75%") is True
    assert intelligence.has_valid_probability("70–80% band") is True
    assert intelligence.has_valid_probability("70 to 80 percent band") is True
    assert intelligence.has_valid_probability("70-80 band") is True
    assert intelligence.has_valid_probability(
        "No estimate — discriminator missing: subsidy terms"
    ) is True
    assert intelligence.has_valid_probability("No estimate") is False
    assert intelligence.has_valid_probability("No estimate —") is False
    assert intelligence.has_valid_probability("No estimate: ") is False
    assert intelligence.has_valid_probability("") is False
    assert intelligence.has_valid_probability(None) is False
    assert intelligence.has_valid_probability("likely") is False

    evidence = _evidence()

    missing = _single_mutation(lambda p: p["bottom_line"].pop("probability"))
    assert intelligence.validate_analysis(missing, evidence)

    empty = _single_mutation(lambda p: p["bottom_line"].update(probability=""))
    assert intelligence.validate_analysis(empty, evidence)

    alone = _single_mutation(
        lambda p: p["bottom_line"].update(probability="No estimate")
    )
    assert intelligence.validate_analysis(alone, evidence)

    justified = _single_mutation(
        lambda p: p["bottom_line"].update(
            probability="No estimate — discriminator missing: subsidy terms"
        )
    )
    assert intelligence.validate_analysis(justified, evidence) == []

    missing_basis = _single_mutation(
        lambda p: p["bottom_line"].update(confidence_basis="")
    )
    assert intelligence.validate_analysis(missing_basis, evidence)

    bad_confidence = _single_mutation(
        lambda p: p["bottom_line"].update(confidence="Very High")
    )
    assert intelligence.validate_analysis(bad_confidence, evidence)

    merged = _single_mutation(
        lambda p: p["bottom_line"].update(probability="75% confidence")
    )
    assert intelligence.validate_analysis(merged, evidence)

    missing_key_prob = _single_mutation(
        lambda p: p["key_judgments"][0].update(probability="")
    )
    assert intelligence.validate_analysis(missing_key_prob, evidence)

    bad_key_prob = _single_mutation(
        lambda p: p["key_judgments"][0].update(probability="No estimate")
    )
    assert intelligence.validate_analysis(bad_key_prob, evidence)

    doc = intelligence.analysis_document(
        VALID_PAYLOAD,
        evidence,
        theme={"title": "Theme", "description": "Description"},
        interest_name="Fixture Interest",
        run_date="2026-08-08",
    )
    caveats = _section_text(doc.to_dict(), "Confidence and caveats")
    assert "Probability: 70–80% band" in caveats
    assert "Confidence: Moderate" in caveats


def test_ach_requires_three_hypotheses_null_deception_diagnosticity_and_non_diagnostic_item():
    evidence = _evidence()
    assert intelligence.validate_analysis(VALID_PAYLOAD, evidence) == []

    diagnostics = intelligence.compute_diagnosticity(VALID_PAYLOAD, ["A1", "A2"])
    assert diagnostics["A1"]["diagnostic"] is False
    assert diagnostics["A2"]["diagnostic"] is False
    assert diagnostics["A1"]["labels"]["H1"] == "C"

    def fewer_hypotheses(payload):
        payload["competing_hypotheses"]["hypotheses"] = payload[
            "competing_hypotheses"
        ]["hypotheses"][:2]

    def remove_null(payload):
        for hyp in payload["competing_hypotheses"]["hypotheses"]:
            if hyp["kind"] == "null_no_change":
                hyp["kind"] = "alternative"

    def remove_deception(payload):
        hyps = payload["competing_hypotheses"]["hypotheses"]
        payload["competing_hypotheses"]["hypotheses"] = [
            hyp for hyp in hyps if hyp["kind"] != "deception"
        ]

    def duplicate_hypothesis_id(payload):
        payload["competing_hypotheses"]["hypotheses"][1]["id"] = "H1"

    def bad_kind(payload):
        payload["competing_hypotheses"]["hypotheses"][0]["kind"] = "guess"

    def bad_rank(payload):
        payload["competing_hypotheses"]["hypotheses"][0]["rank"] = 0

    def rejected_without_reason(payload):
        payload["competing_hypotheses"]["hypotheses"][1]["rejection_reason"] = ""

    def matrix_missing_id(payload):
        payload["competing_hypotheses"]["hypotheses"][0]["matrix"].pop("A2")

    def matrix_bad_label(payload):
        payload["competing_hypotheses"]["hypotheses"][0]["matrix"]["A2"] = "X"

    def matrix_extra_id(payload):
        payload["competing_hypotheses"]["hypotheses"][0]["matrix"]["A9"] = "C"

    def hypothesis_without_inconsistent_cell(payload):
        payload["competing_hypotheses"]["hypotheses"][1]["matrix"]["A2"] = "C"

    def missing_ranking(payload):
        payload["competing_hypotheses"]["ranking"] = ""

    def no_non_diagnostic_item(payload):
        payload["competing_hypotheses"]["hypotheses"][0]["matrix"] = {
            "A1": "C", "A2": "I",
        }
        payload["competing_hypotheses"]["hypotheses"][1]["matrix"] = {
            "A1": "I", "A2": "C",
        }
        payload["competing_hypotheses"]["hypotheses"][2]["matrix"] = {
            "A1": "C", "A2": "I",
        }
        payload["competing_hypotheses"]["hypotheses"][3]["matrix"] = {
            "A1": "C", "A2": "I",
        }

    for mutator in (
        fewer_hypotheses,
        remove_null,
        remove_deception,
        duplicate_hypothesis_id,
        bad_kind,
        bad_rank,
        rejected_without_reason,
        matrix_missing_id,
        matrix_bad_label,
        matrix_extra_id,
        hypothesis_without_inconsistent_cell,
        missing_ranking,
        no_non_diagnostic_item,
    ):
        assert intelligence.validate_analysis(_single_mutation(mutator), evidence), (
            mutator.__name__
        )

    justified_absent = _single_mutation(
        lambda p: (
            remove_deception(p),
            p["competing_hypotheses"].update(
                deception_not_applicable_reason=(
                    "Evidence could not have been manufactured by an actor."
                )
            ),
        )
    )
    # The mutation removed deception but the replacement leaves three hypotheses,
    # including null/no-change; the written justification makes it valid.
    assert intelligence.validate_analysis(justified_absent, evidence) == []

    # A third evidence item adds a diagnostic row while the first two stay
    # non-diagnostic, and every hypothesis still has at least one I cell.
    third = intelligence.EvidenceItem(
        id="A3",
        article_id=3,
        title="Independent audit",
        url="https://evidence.test/a3",
        publisher="Audit Office",
        date="2026-08-08",
        source_type="official_statement",
        content="An audit found no manipulation of the July capacity figures.",
        source_meta={"content_type": "official_statement", "status": "official"},
    )
    extended = copy.deepcopy(VALID_PAYLOAD)
    extended["evidence"]["items"].append(
        {
            "evidence_id": "A3",
            "item": "Audit finding on the July figures",
            "reliability_access": "Published audit statement.",
            "supports": "Independent review of the reported figures.",
            "rules_out": "Rules out formal findings of manipulation.",
        }
    )
    labels = ["I", "C", "NA", "C"]
    for hyp, label in zip(extended["competing_hypotheses"]["hypotheses"], labels):
        hyp["matrix"]["A3"] = label
    assert intelligence.validate_analysis(extended, [*evidence, third]) == []
    diag = intelligence.compute_diagnosticity(extended, ["A1", "A2", "A3"])
    assert diag["A1"]["diagnostic"] is False
    assert diag["A2"]["diagnostic"] is False
    assert diag["A3"]["diagnostic"] is True

    doc = intelligence.analysis_document(
        VALID_PAYLOAD,
        evidence,
        theme={"title": "Theme", "description": "Description"},
        interest_name="Fixture Interest",
        run_date="2026-08-08",
    )
    competing = _section_text(doc.to_dict(), "Competing hypotheses")
    assert "H2" in competing and "H3" in competing
    assert "rejected" in competing
    assert "Capacity growth already reported" in competing
    assert "Reasons for rejection" not in competing  # rendered per hypothesis
    assert "Non-diagnostic" in competing


def test_assumptions_and_premortem_dispositions_and_collection_requirements():
    evidence = _evidence()
    assert intelligence.validate_analysis(VALID_PAYLOAD, evidence) == []

    def assert_invalid(mutator):
        assert intelligence.validate_analysis(_single_mutation(mutator), evidence)

    assert_invalid(lambda p: p["assumptions"][0].update(status=""))
    assert_invalid(lambda p: p["assumptions"][0].update(status="X"))
    assert_invalid(lambda p: p["assumptions"][0].update(assumption=""))
    assert_invalid(lambda p: p["assumptions"][0].update(if_false=""))
    assert_invalid(lambda p: p["assumptions"][0].update(falsifier=""))
    assert_invalid(lambda p: p.update(assumptions=[]))

    def no_u_without_note(payload):
        for assumption in payload["assumptions"]:
            if assumption["status"] == "U":
                assumption["status"] = "C"
        payload["unsupported_assumption_note"] = ""

    no_u = _single_mutation(no_u_without_note)
    assert intelligence.validate_analysis(no_u, evidence)

    no_u_justified = copy.deepcopy(no_u)
    no_u_justified["unsupported_assumption_note"] = (
        "Every load-bearing assumption has at least contested support."
    )
    assert intelligence.validate_analysis(no_u_justified, evidence) == []

    assert_invalid(lambda p: p["premortem"][0].update(cause=""))
    assert_invalid(lambda p: p["premortem"][0].update(disposition="ignored"))
    assert_invalid(lambda p: p["premortem"][0].update(reason=""))
    assert_invalid(lambda p: p.update(premortem=[]))

    doc = intelligence.analysis_document(
        VALID_PAYLOAD,
        evidence,
        theme={"title": "Theme", "description": "Description"},
        interest_name="Fixture Interest",
        run_date="2026-08-08",
    )
    data = doc.to_dict()
    assumptions = _section_text(data, "Assumptions")
    assert "[S]" in assumptions and "[C]" in assumptions and "[U]" in assumptions
    assert "If false: Projects stall despite demand." in assumptions
    assert "Falsifier: The operator reports longer connection queues." in assumptions
    gaps = _section_text(data, "Gaps and collection requirements")
    assert "Collection requirement (unsupported assumption U)" in gaps
    assert "Grid connection queues do not worsen." in gaps
    alternatives = _section_text(data, "Alternatives and scenarios")
    for disposition in ("accepted", "mitigated", "rejected"):
        assert f"Premortem cause ({disposition})" in alternatives


def test_estimative_scenarios_indicators_and_refusal_flags():
    evidence = _evidence()
    assert intelligence.validate_analysis(VALID_PAYLOAD, evidence) == []
    assert intelligence.is_estimative(VALID_PAYLOAD) is True

    def assert_invalid(mutator):
        errors = intelligence.validate_analysis(_single_mutation(mutator), evidence)
        assert errors, "expected validation error"

    assert_invalid(lambda p: p["alternatives"].update(drivers=["one", "two"]))
    assert_invalid(
        lambda p: p["alternatives"].update(
            drivers=["one", "two", "three", "four", "five", "six"]
        )
    )
    assert_invalid(lambda p: p["alternatives"].update(drivers=["a", "", "c"]))
    assert_invalid(
        lambda p: p["alternatives"].update(
            scenarios=p["alternatives"]["scenarios"][:3]
        )
    )
    assert_invalid(
        lambda p: p["alternatives"].update(
            scenarios=p["alternatives"]["scenarios"]
            + [{"name": "Extra", "role": "mainline", "description": "x"}]
        )
    )
    assert_invalid(lambda p: p["alternatives"]["scenarios"][0].pop("role"))
    assert_invalid(
        lambda p: p["alternatives"]["scenarios"][1].update(role="mainline")
    )
    assert_invalid(
        lambda p: p["alternatives"]["scenarios"][3].update(role="other")
    )
    assert_invalid(
        lambda p: p["alternatives"]["scenarios"][0].update(name="")
    )
    assert_invalid(
        lambda p: p["alternatives"]["scenarios"][1].update(
            name=p["alternatives"]["scenarios"][0]["name"]
        )
    )
    assert_invalid(lambda p: p["alternatives"].pop("nightmare"))
    assert_invalid(
        lambda p: p["alternatives"]["nightmare"].update(name="")
    )
    assert_invalid(
        lambda p: p["alternatives"]["nightmare"].update(description="")
    )
    assert_invalid(
        lambda p: p["alternatives"]["nightmare"].update(
            name=p["alternatives"]["scenarios"][0]["name"]
        )
    )
    assert_invalid(lambda p: p["alternatives"].update(applicable=False))
    assert_invalid(lambda p: p["indicators"].update(applicable=False))
    assert_invalid(
        lambda p: p["indicators"].update(items=p["indicators"]["items"][:4])
    )
    assert_invalid(
        lambda p: p["indicators"].update(
            items=p["indicators"]["items"]
            + [copy.deepcopy(p["indicators"]["items"][0])]
            + [copy.deepcopy(p["indicators"]["items"][0])]
            + [copy.deepcopy(p["indicators"]["items"][0])]
            + [copy.deepcopy(p["indicators"]["items"][0])]
            + [copy.deepcopy(p["indicators"]["items"][0])]
        )
    )
    for field in (
        "indicator", "definition", "threshold", "source",
        "discriminates", "review_date",
    ):
        assert_invalid(
            lambda p, field=field: p["indicators"]["items"][0].update(
                {field: ""}
            )
        )
    assert_invalid(
        lambda p: p["indicators"]["items"][0].update(review_date="2026/10/01")
    )
    assert_invalid(
        lambda p: p["indicators"]["items"][0].update(review_date="2026-13-40")
    )

    def non_estimative(payload):
        payload["question"]["estimative"] = False
        payload["alternatives"] = {
            "applicable": False,
            "explanation": "The question is not estimative; scenarios do not apply.",
            "drivers": [],
            "scenarios": [],
        }
        payload["indicators"] = {
            "applicable": False,
            "explanation": "No forecast horizon exists, so indicators do not apply.",
            "items": [],
        }

    non_est = _single_mutation(non_estimative)
    assert intelligence.validate_analysis(non_est, evidence) == []
    assert intelligence.is_estimative(non_est) is False

    def non_estimative_no_alt_expl(payload):
        non_estimative(payload)
        payload["alternatives"]["explanation"] = ""

    def non_estimative_no_ind_expl(payload):
        non_estimative(payload)
        payload["indicators"]["explanation"] = ""

    assert intelligence.validate_analysis(
        _single_mutation(non_estimative_no_alt_expl), evidence
    )
    assert intelligence.validate_analysis(
        _single_mutation(non_estimative_no_ind_expl), evidence
    )

    doc = intelligence.analysis_document(
        VALID_PAYLOAD,
        evidence,
        theme={"title": "Theme", "description": "Description"},
        interest_name="Fixture Interest",
        run_date="2026-08-08",
    )
    alternatives = _section_text(doc.to_dict(), "Alternatives and scenarios")
    assert "Nightmare (kept separate from the ranked scenarios)" in alternatives
    for name in (
        "Timely review", "Delayed terms", "Faster approvals",
        "Connection bottleneck",
    ):
        assert name in alternatives
    indicators = _section_text(doc.to_dict(), "Indicators")
    assert indicators.count("Review date:") == 5
    assert "Definition:" in indicators and "Discriminates:" in indicators

    # Refusal flags: point estimates are invalid; justified "No estimate" is valid.
    def no_estimates(payload):
        payload["bottom_line"]["probability"] = (
            "No estimate — discriminator missing: subsidy terms"
        )
        for judgment in payload["key_judgments"]:
            judgment["probability"] = (
                "No estimate — discriminator missing: subsidy terms"
            )
        payload["question"]["refusal_test_failed"] = (
            "The question fails the observability test; subsidy terms are concealed."
        )

    for flag in ("cloud_like", "unfalsifiable", "insider_concealed"):
        point = _single_mutation(lambda p, flag=flag: p["question"].update({flag: True}))
        assert intelligence.validate_analysis(point, evidence)

        refused = _single_mutation(
            lambda p, flag=flag: (
                p["question"].update({flag: True}),
                no_estimates(p),
            )
        )
        assert intelligence.validate_analysis(refused, evidence) == []

        missing_test = _single_mutation(
            lambda p, flag=flag: (
                p["question"].update({flag: True}),
                no_estimates(p),
                p["question"].update(refusal_test_failed=""),
            )
        )
        assert intelligence.validate_analysis(missing_test, evidence)

    long_horizon = _single_mutation(
        lambda p: p["question"].update(horizon_years=7)
    )
    assert intelligence.validate_analysis(long_horizon, evidence)

    long_refused = _single_mutation(
        lambda p: (
            p["question"].update(horizon_years=7),
            no_estimates(p),
        )
    )
    assert intelligence.validate_analysis(long_refused, evidence) == []

    boundary = _single_mutation(
        lambda p: p["question"].update(horizon_years=5)
    )
    assert intelligence.validate_analysis(boundary, evidence) == []

    partial_refusal = _single_mutation(
        lambda p: (
            p["question"].update(cloud_like=True),
            no_estimates(p),
            p["key_judgments"][0].update(probability="60%"),
        )
    )
    assert intelligence.validate_analysis(partial_refusal, evidence)


def test_estimative_payload_rejects_explanation_only_not_applicable_scenarios_and_indicators():
    evidence = _evidence()
    payload = copy.deepcopy(VALID_PAYLOAD)
    payload["question"]["estimative"] = True
    payload["alternatives"] = {
        "applicable": False,
        "explanation": "Scenarios skipped with a non-empty explanation.",
        "drivers": [],
        "scenarios": [],
    }
    payload["indicators"] = {
        "applicable": False,
        "explanation": "Indicators skipped with a non-empty explanation.",
        "items": [],
    }

    errors = intelligence.validate_analysis(payload, evidence)
    assert errors
    assert any("alternatives.applicable" in error for error in errors)
    assert any("indicators.applicable" in error for error in errors)

    # Explanation-only non-applicability remains valid only for non-estimative
    # questions (covered by test_estimative_scenarios_indicators_and_refusal_flags).
    non_estimative = copy.deepcopy(payload)
    non_estimative["question"]["estimative"] = False
    assert intelligence.validate_analysis(non_estimative, evidence) == []


def test_traceability_rejects_fabricated_quotes_numbers_and_sources(store):
    evidence = _evidence()
    assert intelligence.validate_analysis(VALID_PAYLOAD, evidence) == []

    def quote_in_evidence(payload):
        payload["evidence"]["items"][0]["supports"] = (
            'A spokesperson said "the grid will double by winter".'
        )

    assert intelligence.validate_analysis(
        _single_mutation(quote_in_evidence), evidence
    )

    def cooked_quote_in_judgment(payload):
        payload["bottom_line"]["judgment"] = (
            "Officials said “storage will be nationalized by spring” before the review."
        )

    assert intelligence.validate_analysis(
        _single_mutation(cooked_quote_in_judgment), evidence
    )

    def verbatim_quote(payload):
        payload["evidence"]["items"][0]["supports"] = (
            'The report said "storage capacity rose by 12 percent".'
        )

    assert intelligence.validate_analysis(
        _single_mutation(verbatim_quote), evidence
    ) == []

    def fabricated_number_in_bottom_line(payload):
        payload["bottom_line"]["judgment"] = (
            "Storage investment will rise by 347 units before the review."
        )

    assert intelligence.validate_analysis(
        _single_mutation(fabricated_number_in_bottom_line), evidence
    )

    def fabricated_number_in_key_judgment(payload):
        payload["key_judgments"][0]["text"] = "Capacity grows by 999 megawatts."

    assert intelligence.validate_analysis(
        _single_mutation(fabricated_number_in_key_judgment), evidence
    )

    def year_is_allowed(payload):
        payload["key_judgments"][0]["text"] = (
            "Storage capacity growth will continue through 2028."
        )

    assert intelligence.validate_analysis(
        _single_mutation(year_is_allowed), evidence
    ) == []

    def fabricated_evidence_id(payload):
        payload["evidence"]["items"][0]["evidence_id"] = "A9"

    assert intelligence.validate_analysis(
        _single_mutation(fabricated_evidence_id), evidence
    )

    def duplicate_evidence_id(payload):
        payload["evidence"]["items"][1]["evidence_id"] = "A1"

    assert intelligence.validate_analysis(
        _single_mutation(duplicate_evidence_id), evidence
    )

    def fabricated_evidence_url_field(payload):
        payload["evidence"]["items"][0]["url"] = "https://fabricated.test/injected"

    assert intelligence.validate_analysis(
        _single_mutation(fabricated_evidence_url_field), evidence
    )

    def model_sources_are_ignored(payload):
        payload["sources"] = [
            {"title": "Fabricated", "url": "https://fabricated.test/source"}
        ]

    with_ignored_sources = _single_mutation(model_sources_are_ignored)
    assert intelligence.validate_analysis(with_ignored_sources, evidence) == []
    doc = intelligence.analysis_document(
        with_ignored_sources,
        evidence,
        theme={"title": "Theme", "description": "Description"},
        interest_name="Fixture Interest",
        run_date="2026-08-08",
    )
    markdown = doc.to_markdown()
    assert "https://fabricated.test/source" not in markdown
    assert {source.url for source in doc.sections[-1].sources} <= {
        item.url for item in evidence
    }

    # Cross-run / cross-interest articles never enter evidence or the prompt.
    prior_run = store.create_run("Fixture Interest")["id"]
    _insert_article(
        store,
        prior_run,
        url="https://other-run.test/leak",
        title="CROSS_RUN_LEAK_TITLE",
        content="CROSS_RUN_LEAK_BODY",
    )
    run_id, themes = _seed_run(store)
    other_run = store.create_run("Other Interest")["id"]
    _insert_article(
        store,
        other_run,
        url="https://other-interest.test/leak",
        title="CROSS_INTEREST_LEAK_TITLE",
        content="CROSS_INTEREST_LEAK_BODY",
    )
    built = intelligence.build_evidence(store, run_id, themes[0])
    assert [item.id for item in built] == ["A1", "A2"]
    assert [item.url for item in built] == [
        "https://current.test/a1",
        "https://current.test/a2",
    ]
    prompt = prompts_intelligence.build_user_prompt(
        themes[0], built, _interest()
    )
    for marker in (
        "CROSS_RUN_LEAK",
        "CROSS_INTEREST_LEAK",
        "https://other-run.test/leak",
        "https://other-interest.test/leak",
    ):
        assert marker not in prompt


def test_traceability_rejects_fabricated_quotes_and_numbers_across_prose():
    evidence = _evidence()
    assert intelligence.validate_analysis(VALID_PAYLOAD, evidence) == []

    cases = {
        "premortem quote": lambda p: p["premortem"][0].update(
            cause='The ministry said "the review will be cancelled".'
        ),
        "premortem number": lambda p: p["premortem"][0].update(
            reason="Capacity was revised down by 450 units."
        ),
        "assumption quote": lambda p: p["assumptions"][0].update(
            if_false='The ministry said "terms will never arrive".'
        ),
        "assumption number": lambda p: p["assumptions"][0].update(
            if_false="The investment case weakens by 450 units."
        ),
        "evidence supports number": lambda p: p["evidence"]["items"][0].update(
            supports="Capacity growth supports 88 new projects."
        ),
        "evidence item number": lambda p: p["evidence"]["items"][0].update(
            item="Grid operator statement on 88 new projects"
        ),
        "evidence reliability number": lambda p: p["evidence"]["items"][0].update(
            reliability_access="Commercial reporting covering 88 operators."
        ),
        "evidence rules_out number": lambda p: p["evidence"]["items"][0].update(
            rules_out="Rules out 88 flat months."
        ),
        "strongest number": lambda p: p["evidence"].update(
            strongest="A2, the official statement fixing 88 review dates."
        ),
        "thinnest quote": lambda p: p["evidence"].update(
            thinnest='A1, a report saying "capacity will triple".'
        ),
        "hypothesis quote": lambda p: p["competing_hypotheses"][
            "hypotheses"
        ][0].update(
            text='Investment accelerates because "capacity will triple".'
        ),
        "scenario quote": lambda p: p["alternatives"]["scenarios"][0].update(
            description='Terms arrive because "terms are imminent".'
        ),
        "indicator definition number": lambda p: p["indicators"]["items"][
            0
        ].update(definition="Ministry publishes 88 formal terms."),
        "observable number": lambda p: p["what_would_change"][0].update(
            observable="The ministry announces 88 delayed reviews."
        ),
        "gap number": lambda p: p["gaps"][0].update(
            where="Ministry publications and 88 archives"
        ),
        "caveat number": lambda p: p["confidence_caveats"].update(
            limits="This assessment covers 88 evidence items."
        ),
    }
    for label, mutator in cases.items():
        errors = intelligence.validate_analysis(
            _single_mutation(mutator), evidence
        )
        assert errors, label


def test_traceability_keeps_only_deliberate_analytical_exemptions():
    evidence = _evidence()

    def analytical_numbers_and_scenario_name(payload):
        payload["alternatives"]["scenarios"][0]["description"] = (
            'The "Timely review" scenario arrives early and investment '
            "reaches 450 units."
        )
        payload["alternatives"]["nightmare"]["description"] = (
            "Queues lengthen to 450 projects."
        )
        payload["indicators"]["items"][0]["threshold"] = (
            "Above 450 megawatts"
        )
        payload["base_rate"]["reference_class"] = (
            "450 scheduled subsidy reviews"
        )
        payload["base_rate"]["benchmark"] = "450-case no-change baseline"

    assert intelligence.validate_analysis(
        _single_mutation(analytical_numbers_and_scenario_name), evidence
    ) == []


def test_probability_note_band_restatement_is_traceable():
    evidence = _evidence()

    def band_restatement(payload):
        payload["confidence_caveats"]["probability_note"] = (
            "The 70–80% band reflects only two current-run evidence items."
        )

    assert intelligence.validate_analysis(
        _single_mutation(band_restatement), evidence
    ) == []

    def untraceable_probability_note_number(payload):
        payload["confidence_caveats"]["probability_note"] = (
            "The band reflects 450 current-run evidence items."
        )

    errors = intelligence.validate_analysis(
        _single_mutation(untraceable_probability_note_number), evidence
    )
    assert any(
        "confidence_caveats.probability_note" in error for error in errors
    )


def test_one_analysis_per_theme_record_and_no_regeneration(store):
    run_id, themes = _seed_run(
        store,
        themes=(
            ("Storage subsidy review", "Ministry reviews storage subsidies.", (1, 2)),
            ("Grid connection queue", "Grid queues face new pressure.", (1, 2)),
        ),
    )
    llm = _FakeLLM()
    pipeline = _pipeline(store)
    interest = _interest()

    asyncio.run(pipeline._intelligence(run_id, interest, llm))
    assert len(llm.calls) == 2
    assert len(themes) == 2
    for theme in themes:
        rows = [
            row
            for row in store.get_deliverables_for_theme(theme["id"])
            if row["deliverable_type"] == "intelligence_analysis"
        ]
        assert len(rows) == 1
        data, doc = _saved_document(store, theme["id"])
        assert tuple(section.heading for section in doc.sections) == (
            prompts_intelligence.REQUIRED_SECTIONS
        )
    assert store.get_run(run_id)["current_stage"] == "intelligence"

    # Rerunning the stage for the same run never regenerates or duplicates.
    first_content = store.get_deliverable(
        themes[0]["id"], "intelligence_analysis"
    )["content"]
    asyncio.run(pipeline._intelligence(run_id, interest, llm))
    assert len(llm.calls) == 2
    for theme in themes:
        rows = [
            row
            for row in store.get_deliverables_for_theme(theme["id"])
            if row["deliverable_type"] == "intelligence_analysis"
        ]
        assert len(rows) == 1
    assert store.get_deliverable(
        themes[0]["id"], "intelligence_analysis"
    )["content"] == first_content

    # Store idempotence is the guarantee behind no regeneration.
    assert store.insert_deliverable(
        theme_id=themes[0]["id"],
        deliverable_type="intelligence_analysis",
        content="replacement content",
    ) is False
    assert store.get_deliverable(
        themes[0]["id"], "intelligence_analysis"
    )["content"] == first_content
    assert store.insert_deliverable(
        theme_id=themes[0]["id"],
        deliverable_type="summary",
        content="summary content",
    ) is True
    assert store.insert_deliverable(
        theme_id=themes[0]["id"],
        deliverable_type="summary",
        content="summary content two",
    ) is False
    assert store.get_deliverable(themes[0]["id"], "missing_type") is None

    # A later run creates a new run-local theme with its own new analysis.
    second_run_id, second_themes = _seed_run(
        store,
        url_prefix="https://second-run.test",
        themes=(("Storage subsidy review", "Ministry reviews storage subsidies.", (1, 2)),),
    )
    assert second_themes[0]["id"] != themes[0]["id"]
    asyncio.run(pipeline._intelligence(second_run_id, interest, llm))
    assert len(llm.calls) == 3
    assert store.get_deliverable(
        second_themes[0]["id"], "intelligence_analysis"
    ) is not None
    assert store.get_deliverable(
        themes[0]["id"], "intelligence_analysis"
    )["content"] == first_content

    # Disabled interests return before any call or deliverable.
    disabled_run_id, disabled_themes = _seed_run(
        store, url_prefix="https://disabled-run.test"
    )
    calls_before = len(llm.calls)
    asyncio.run(
        pipeline._intelligence(
            disabled_run_id,
            _interest(enable_intelligence_analysis=False),
            llm,
        )
    )
    assert len(llm.calls) == calls_before
    assert store.get_deliverable(
        disabled_themes[0]["id"], "intelligence_analysis"
    ) is None
    assert store.get_run(disabled_run_id)["current_stage"] is None


def test_rapid_assessment_label_and_prompt(store):
    run_id, themes = _seed_run(store)
    llm = _FakeLLM()
    pipeline = _pipeline(store)

    asyncio.run(
        pipeline._intelligence(
            run_id, _interest(intelligence_rapid_check=True), llm
        )
    )
    assert len(llm.calls) == 1
    system = llm.calls[0][0]["content"]
    assert system == prompts_intelligence.RAPID_SYSTEM
    assert "five-habit" in system
    assert "Rapid assessment, unverified" in llm.calls[0][-1]["content"]

    data, doc = _saved_document(store, themes[0]["id"])
    assert "Rapid assessment, unverified" in doc.kicker
    assert "Rapid assessment, unverified" in doc.notes
    assert "Rapid assessment, unverified" in doc.to_markdown()
    assert "Fixture Interest · Intelligence analysis" in doc.kicker
    assert "2026-08-08" in doc.kicker or "20" in doc.kicker
    assert doc.footer_note == compose.footer_note("Fixture Interest")

    normal_run_id, normal_themes = _seed_run(
        store, url_prefix="https://normal-run.test"
    )
    normal_llm = _FakeLLM()
    asyncio.run(
        pipeline._intelligence(
            normal_run_id, _interest(intelligence_rapid_check=False), normal_llm
        )
    )
    assert normal_llm.calls[0][0]["content"] == prompts_intelligence.INTELLIGENCE_SYSTEM
    _, normal_doc = _saved_document(store, normal_themes[0]["id"])
    assert "Rapid assessment, unverified" not in normal_doc.to_markdown()
    assert "Rapid assessment, unverified" not in normal_doc.kicker


def test_invalid_then_valid_repair_and_persistent_failure_disclosure(store):
    run_id, themes = _seed_run(store)
    invalid_response = json.dumps({"bottom_line": {}})
    repair_llm = _FakeLLM(responses=[invalid_response, json.dumps(VALID_PAYLOAD)])
    pipeline = _pipeline(store)

    asyncio.run(pipeline._intelligence(run_id, _interest(), repair_llm))
    assert len(repair_llm.calls) == 2
    second_call_messages = repair_llm.calls[1]
    assert second_call_messages[1]["content"] == invalid_response or any(
        invalid_response in message["content"] for message in second_call_messages
    )
    assert any(
        "validation" in message["content"].lower()
        or "missing required" in message["content"].lower()
        for message in second_call_messages
    )
    repair_text = "\n".join(message["content"] for message in second_call_messages)
    assert "bottom_line" in repair_text
    data, doc = _saved_document(store, themes[0]["id"])
    assert tuple(section.heading for section in doc.sections) == (
        prompts_intelligence.REQUIRED_SECTIONS
    )
    rows = [
        row
        for row in store.get_deliverables_for_theme(themes[0]["id"])
        if row["deliverable_type"] == "intelligence_analysis"
    ]
    assert len(rows) == 1
    assert "Storage investment is likely to accelerate" in doc.to_markdown()

    failure_run, failure_themes = _seed_run(
        store, url_prefix="https://failure-run.test"
    )
    failure_llm = _FakeLLM(responses=[invalid_response, invalid_response])
    asyncio.run(pipeline._intelligence(failure_run, _interest(), failure_llm))
    assert len(failure_llm.calls) == 2
    rows = [
        row
        for row in store.get_deliverables_for_theme(failure_themes[0]["id"])
        if row["deliverable_type"] == "intelligence_analysis"
    ]
    assert len(rows) == 1
    failure_data, failure_doc = _saved_document(store, failure_themes[0]["id"])
    assert tuple(section.heading for section in failure_doc.sections) == (
        prompts_intelligence.REQUIRED_SECTIONS
    )
    for section in failure_doc.sections:
        assert section.heading
        assert section.blocks
        assert (
            " ".join(
                block.text if isinstance(block, Paragraph) else " ".join(block.items)
                for block in section.blocks
            ).strip()
        )
    failure_text = failure_doc.to_markdown()
    assert "No compliant" in failure_text
    assert "fabricated" in failure_text.lower()
    assert "Validation errors" in failure_text
    assert "bottom_line" in failure_text
    assert "http://" not in failure_text and "https://" not in failure_text
    assert "%" not in failure_text
    assert not failure_doc.sections[-1].sources

    # Parse failures retry once too, and persistent parse failure is disclosed.
    parse_run, parse_themes = _seed_run(
        store, url_prefix="https://parse-run.test"
    )
    parse_llm = _FakeLLM(responses=["not json at all", "still not json"])
    asyncio.run(pipeline._intelligence(parse_run, _interest(), parse_llm))
    assert len(parse_llm.calls) == 2
    parse_rows = [
        row
        for row in store.get_deliverables_for_theme(parse_themes[0]["id"])
        if row["deliverable_type"] == "intelligence_analysis"
    ]
    assert len(parse_rows) == 1
    _, parse_doc = _saved_document(store, parse_themes[0]["id"])
    assert tuple(section.heading for section in parse_doc.sections) == (
        prompts_intelligence.REQUIRED_SECTIONS
    )
    assert "No compliant" in parse_doc.to_markdown()

    # Exceptions are caught per theme and stored as a failure document.
    exc_run, exc_themes = _seed_run(store, url_prefix="https://exc-run.test")
    exc_llm = _FakeLLM(error=RuntimeError("fixture failure"))
    asyncio.run(pipeline._intelligence(exc_run, _interest(), exc_llm))
    assert len(exc_llm.calls) == 1
    exc_rows = [
        row
        for row in store.get_deliverables_for_theme(exc_themes[0]["id"])
        if row["deliverable_type"] == "intelligence_analysis"
    ]
    assert len(exc_rows) == 1
    _, exc_doc = _saved_document(store, exc_themes[0]["id"])
    assert tuple(section.heading for section in exc_doc.sections) == (
        prompts_intelligence.REQUIRED_SECTIONS
    )
    assert "No compliant" in exc_doc.to_markdown()


def test_theme_without_evidence_stores_no_estimate_disclosure_without_llm(store):
    run_id, themes = _seed_run(store, themes=(("Empty theme", "No sources linked.", ()),))
    llm = _FakeLLM()
    assert intelligence.build_evidence(store, run_id, themes[0]) == []

    asyncio.run(_pipeline(store)._intelligence(run_id, _interest(), llm))
    assert llm.calls == []
    rows = [
        row
        for row in store.get_deliverables_for_theme(themes[0]["id"])
        if row["deliverable_type"] == "intelligence_analysis"
    ]
    assert len(rows) == 1
    data, doc = _saved_document(store, themes[0]["id"])
    assert tuple(section.heading for section in doc.sections) == (
        prompts_intelligence.REQUIRED_SECTIONS
    )
    for section in doc.sections:
        assert section.blocks
        text = " ".join(
            block.text if isinstance(block, Paragraph) else " ".join(block.items)
            for block in section.blocks
        ).strip()
        assert text
    bottom = _section_text(data, "Bottom line")
    assert "No estimate — no current-run evidence was available for this theme." in bottom
    text = doc.to_markdown()
    assert "No estimate — no current-run evidence was available for this theme." in text
    assert "http://" not in text and "https://" not in text
    assert "%" not in text
    assert "fabricated" in text.lower()
    assert not doc.sections[-1].sources
    assert "Rapid assessment, unverified" not in text

    # Rapid label is still applied to a no-evidence disclosure.
    rapid_run, rapid_themes = _seed_run(
        store,
        url_prefix="https://rapid-run.test",
        themes=(("Empty rapid theme", "No sources linked.", ()),),
    )
    rapid_llm = _FakeLLM()
    asyncio.run(
        _pipeline(store)._intelligence(
            rapid_run, _interest(intelligence_rapid_check=True), rapid_llm
        )
    )
    assert rapid_llm.calls == []
    _, rapid_doc = _saved_document(store, rapid_themes[0]["id"])
    assert "Rapid assessment, unverified" in rapid_doc.kicker
    assert "Rapid assessment, unverified" in rapid_doc.notes


def test_pipeline_run_calls_intelligence_after_generate_before_brief(store):
    class RecordingPipeline(Pipeline):
        def __init__(self):
            super().__init__(
                store=store,
                settings={"global": {}},
                api_key="fixture-key",
            )
            self.stages = []

        async def _scrape(self, run_id, interest):
            self.stages.append("scrape")

        async def _analyze(self, run_id, interest, llm):
            self.stages.append("analyze")

        async def _generate(self, run_id, interest, llm):
            self.stages.append("generate")

        async def _intelligence(self, run_id, interest, llm):
            self.stages.append("intelligence")

        async def _brief(self, run_id, interest, llm):
            self.stages.append("brief")

    pipeline = RecordingPipeline()
    run_id = asyncio.run(pipeline.run(_interest()))
    assert pipeline.stages == [
        "scrape", "analyze", "generate", "intelligence", "brief",
    ]
    assert store.get_run(run_id)["status"] == "completed"
