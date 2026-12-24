"""Editorial scope and source-aware prompt integration for ordinary outputs.

The analyze prompt carries each article's factual source metadata and the
separation-of-collection rules; every ordinary output stage receives the
interest's editorial guidance without importing article bodies or material
from other interests/runs.
"""

# version: 0.1.0

from __future__ import annotations

import asyncio
import json
import re

from newspipeline import scopes
from newspipeline.pipeline import Pipeline, _source_metadata_line


class _CapturingLLM:
    """Fake LLM that records every message list and returns schema-valid JSON."""

    def __init__(self, themes: list[dict] | None = None) -> None:
        self.calls: list[list[dict]] = []
        self._themes = themes or []

    async def chat_completion(self, **kwargs):
        messages = kwargs["messages"]
        self.calls.append(messages)
        user = messages[-1]["content"]
        if '"article_indices"' in user:
            return json.dumps(self._themes)
        if '"theme_number"' in user:
            numbers = re.findall(r"^## (\d+)\.", user, re.M)
            return json.dumps({
                "headline": "Fake brief headline",
                "deck": "Fake brief deck.",
                "sections": [
                    {
                        "theme_number": int(n),
                        "heading": f"Fake section {n}",
                        "paragraphs": [f"Fake brief paragraph {n}."],
                    }
                    for n in numbers
                ],
                "what_to_watch": ["Fake watch item"],
            })
        if '"headline"' in user and '"paragraphs"' in user:
            return json.dumps({
                "headline": "Fake summary headline",
                "deck": "Fake summary deck.",
                "paragraphs": ["Fake paragraph one.", "Fake paragraph two."],
            })
        if '"sections"' in user and '"heading"' in user:
            return json.dumps({
                "sections": [
                    {"heading": "Cold open", "paragraphs": ["Fake cold open."]},
                ]
            })
        return "[]"

    async def close(self) -> None:
        pass


def _pipeline(store) -> Pipeline:
    return Pipeline(store=store, settings={"global": {}}, api_key="k")


def _insert_article(
    store,
    run_id: int,
    *,
    url: str,
    title: str = "Article title",
    feed: str = "Feed",
    content: str = "Article body",
    source_meta: dict | str | None = None,
) -> None:
    meta = json.dumps(source_meta) if isinstance(source_meta, dict) else source_meta
    store.insert_article(
        run_id=run_id,
        feed_name=feed,
        url=url,
        title=title,
        author=None,
        published_at="Sat, 08 Aug 2026 06:00:00 +0000",
        excerpt="Excerpt",
        content=content,
        content_status="full",
        source_meta=meta,
    )


def _text(messages: list[dict]) -> str:
    return "\n".join(message["content"] for message in messages)


def test_source_metadata_line_handles_missing_malformed_and_blank_values():
    assert _source_metadata_line({}) == "Source metadata: unspecified"
    assert _source_metadata_line({"source_meta": None}) == "Source metadata: unspecified"
    assert _source_metadata_line({"source_meta": ""}) == "Source metadata: unspecified"
    assert _source_metadata_line({"source_meta": "{}"}) == "Source metadata: unspecified"
    assert _source_metadata_line({"source_meta": "{not json"}) == "Source metadata: unspecified"
    assert _source_metadata_line(
        {"source_meta": json.dumps({"country": "Germany", "affiliation": "  "})}
    ) == "Source metadata: country=Germany"


def test_analyze_prompt_includes_source_metadata_and_separation_rules(store):
    run_id = store.create_run("Germany")["id"]
    _insert_article(
        store, run_id,
        url="https://current.test/commercial",
        title="Commercial report",
        source_meta={
            "source_id": "sz",
            "country": "Germany",
            "region": "Europe",
            "language": "de",
            "ownership": "private",
            "affiliation": "",
            "status": "commercial",
            "content_type": "news_reporting",
            "syndication": "original",
        },
    )
    _insert_article(
        store, run_id,
        url="https://current.test/official",
        title="Official statement",
        source_meta={
            "country": "Russia",
            "region": "Eastern Europe",
            "language": "ru",
            "ownership": "state",
            "affiliation": "Kremlin",
            "status": "official",
            "content_type": "official_statement",
            "syndication": "original",
        },
    )
    _insert_article(
        store, run_id,
        url="https://current.test/no-metadata",
        title="Unlabelled article",
    )
    other_run_id = store.create_run("Geopolitics")["id"]
    _insert_article(
        store, other_run_id,
        url="https://other-interest.test/unique-run-url",
        title="Other interest article",
    )

    interest = {
        "name": "Germany", "feeds": [], "max_themes": 5,
        "editorial_scope": "germany",
    }
    llm = _CapturingLLM()
    asyncio.run(_pipeline(store)._analyze(run_id, interest, llm))

    assert len(llm.calls) == 1
    system = llm.calls[0][0]["content"]
    prompt = llm.calls[0][-1]["content"]
    assert (
        "Source metadata: country=Germany; region=Europe; language=de; "
        "ownership=private; status=commercial; content_type=news_reporting; "
        "syndication=original"
    ) in prompt
    assert (
        "Source metadata: country=Russia; region=Eastern Europe; language=ru; "
        "ownership=state; affiliation=Kremlin; status=official; "
        "content_type=official_statement; syndication=original"
    ) in prompt
    assert prompt.count("Source metadata: ") == 3
    assert "Source metadata: unspecified" in prompt

    lower_system = system.lower()
    assert "attribute every claim to its source" in lower_system
    assert "reporting" in lower_system and "commentary" in lower_system
    assert "official statements" in lower_system and "unverified" in lower_system
    assert "repetition" in lower_system and "corroboration" in lower_system
    assert "artificial consensus" in lower_system
    assert "significant disagreements" in lower_system
    assert "missing material" in lower_system
    assert "without deciding which account is correct" in lower_system
    assert "never import" in lower_system

    assert scopes.guidance_for(interest, "analyze") in system
    assert "https://current.test/commercial" in prompt
    assert "https://current.test/official" in prompt
    assert "https://current.test/no-metadata" in prompt
    assert "https://other-interest.test/unique-run-url" not in prompt


def test_geopolitics_guidance_covers_required_elements(store):
    run_id = store.create_run("Geopolitics")["id"]
    _insert_article(
        store, run_id,
        url="https://current.test/geopolitics",
        title="Geopolitics report",
        content="Geopolitics body",
    )
    other_run_id = store.create_run("Germany")["id"]
    _insert_article(
        store, other_run_id,
        url="https://cross-interest.test/leak",
        title="CROSS_INTEREST_LEAK_MARKER",
        content="CROSS_INTEREST_LEAK_MARKER",
    )
    interest = {
        "name": "Geopolitics", "feeds": [], "max_themes": 5,
        "editorial_scope": "geopolitics",
        "enable_summary": True, "enable_script": False,
        "enable_script_de": False, "enable_brief": False,
    }
    llm = _CapturingLLM(themes=[{
        "title": "Geopolitics theme",
        "description": "Geopolitics theme description.",
        "article_indices": [1],
    }])
    pipeline = _pipeline(store)
    asyncio.run(pipeline._analyze(run_id, interest, llm))
    asyncio.run(pipeline._generate(run_id, interest, llm))

    assert len(llm.calls) == 2
    analyze_text = _text(llm.calls[0])
    summary_text = _text(llm.calls[1])
    required_phrases = [
        "unverified",
        "reported",
        "actors and their stated positions",
        "strategic context",
        "Western and non-Western sources",
        "disputed claims and significant missing evidence",
        "upcoming decisions",
        "reporting, official statements, commentary, and intelligence judgments",
        "West versus rest",
        "article volume",
        "perspective balance",
    ]
    for text in (analyze_text, summary_text):
        lower = text.lower()
        for phrase in required_phrases:
            assert phrase.lower() in lower
        assert "cross-interest" in lower or "cross-run" in lower
        assert "CROSS_INTEREST_LEAK_MARKER" not in text
        assert "https://cross-interest.test/leak" not in text


def test_ruhr_and_germany_guidance(store):
    ruhr = {"name": "Ruhr area", "editorial_scope": "ruhr"}
    for stage in ("analyze", "summary", "script", "script_de", "brief"):
        text = scopes.guidance_for(ruhr, stage).lower()
        assert "municipal and regional politics and administration" in text
        assert "industry, employment, business, and economic transition" in text
        assert "transport, infrastructure, and significant service disruption" in text
        assert "policing, fire, emergency, and major public-safety developments" in text
        assert "education, health, housing, and social policy" in text
        assert "culture and sport" in text
        assert (
            "single-city development must not be described as applying to the "
            "entire ruhr area"
        ) in text
        assert "without evidence for that wider significance" in text

    germany = {"name": "Germany", "editorial_scope": "germany"}
    for stage in ("analyze", "summary", "script", "script_de", "brief"):
        text = scopes.guidance_for(germany, stage).lower()
        assert "federal politics, legislation, elections, and public administration" in text
        assert "economic, labour, industrial, fiscal, and monetary developments" in text
        assert "courts, law, internal security, and defence" in text
        assert "social policy, education, health, migration, and demographic developments" in text
        assert "state-level developments with national significance" in text
        assert "european and international developments with a direct german impact" in text
        assert (
            "general european or world news must not be mislabeled as german "
            "national news merely because it appears in a german outlet"
        ) in text

    # The guidance is actually forwarded into captured pipeline prompts.
    ruhr_run = store.create_run("Ruhr area")["id"]
    _insert_article(store, ruhr_run, url="https://current.test/ruhr", title="Ruhr item")
    ruhr_llm = _CapturingLLM()
    asyncio.run(_pipeline(store)._analyze(
        ruhr_run, {"name": "Ruhr area", "editorial_scope": "ruhr", "max_themes": 5},
        ruhr_llm,
    ))
    assert scopes.guidance_for(ruhr, "analyze") in _text(ruhr_llm.calls[0])

    germany_run = store.create_run("Germany")["id"]
    _insert_article(store, germany_run, url="https://current.test/germany", title="Germany item")
    germany_llm = _CapturingLLM()
    asyncio.run(_pipeline(store)._analyze(
        germany_run, {"name": "Germany", "editorial_scope": "germany", "max_themes": 5},
        germany_llm,
    ))
    assert scopes.guidance_for(germany, "analyze") in _text(germany_llm.calls[0])


def test_summary_and_script_prompts_carry_scope_but_not_article_bodies(store):
    run_id = store.create_run("Geopolitics")["id"]
    _insert_article(
        store, run_id,
        url="https://current.test/body",
        title="Article with body marker",
        content="BODY_MARKER_UNIQUE",
        source_meta={"country": "Germany", "content_type": "news_reporting"},
    )
    interest = {
        "name": "Geopolitics", "editorial_scope": "geopolitics",
        "enable_summary": True, "enable_script": True, "enable_script_de": True,
    }
    pipeline = _pipeline(store)
    llm = _CapturingLLM()
    asyncio.run(pipeline._analyze(run_id, interest, llm))

    assert "Source metadata: country=Germany; content_type=news_reporting" in _text(
        llm.calls[0]
    )
    store.insert_theme(
        run_id=run_id,
        title="Theme Title Marker",
        description="Theme Description Marker",
        source_article_ids=[1],
        order_index=0,
    )
    llm.calls.clear()
    asyncio.run(pipeline._generate(run_id, interest, llm))

    assert len(llm.calls) == 3
    for stage, messages in zip(("summary", "script", "script_de"), llm.calls):
        text = _text(messages)
        assert scopes.guidance_for(interest, stage) in text
        assert "Theme Title Marker" in text
        assert "Theme Description Marker" in text
        assert "BODY_MARKER_UNIQUE" not in text
        assert "https://current.test/body" not in text
        assert "Source metadata:" not in text


def test_brief_prompt_synthesizes_only_current_run_theme_titles_descriptions(store):
    prior_run_id = store.create_run("Geopolitics")["id"]
    store.insert_theme(
        run_id=prior_run_id,
        title="PRIOR_RUN_THEME_MARKER",
        description="Prior run theme description.",
        source_article_ids=[],
        order_index=0,
    )
    store.insert_brief(
        run_id=prior_run_id, content="PRIOR_BRIEF_MARKER", word_count=10,
    )

    run_id = store.create_run("Geopolitics")["id"]
    _insert_article(
        store, run_id,
        url="https://current.test/brief-article",
        title="Current article",
        content="ARTICLE_BODY_MARKER",
        source_meta={"country": "Germany", "content_type": "news_reporting"},
    )
    theme = store.insert_theme(
        run_id=run_id,
        title="Current Theme Title",
        description="Current theme description.",
        source_article_ids=[1],
        order_index=0,
    )
    store.insert_deliverable(
        theme_id=theme["id"],
        deliverable_type="intelligence_analysis",
        content="ANALYSIS_MARKER_SECTION",
    )

    interest = {
        "name": "Geopolitics", "editorial_scope": "geopolitics",
        "enable_brief": True,
    }
    llm = _CapturingLLM()
    asyncio.run(_pipeline(store)._brief(run_id, interest, llm))

    assert len(llm.calls) == 1
    text = _text(llm.calls[0])
    assert "Current Theme Title" in text
    assert "Current theme description." in text
    assert scopes.guidance_for(interest, "brief") in text
    for forbidden in (
        "ARTICLE_BODY_MARKER",
        "ANALYSIS_MARKER_SECTION",
        "PRIOR_RUN_THEME_MARKER",
        "PRIOR_BRIEF_MARKER",
        "Source metadata:",
    ):
        assert forbidden not in text
    assert store.get_brief_for_run(run_id) is not None
    assert store.get_brief_for_run(prior_run_id)["content"] == "PRIOR_BRIEF_MARKER"


def test_custom_editorial_scope_is_forwarded(store):
    run_id = store.create_run("Climate")["id"]
    _insert_article(
        store, run_id,
        url="https://current.test/climate",
        title="Climate article",
        content="Climate article body",
    )
    interest = {
        "name": "Climate", "editorial_scope": "Climate policy",
        "max_themes": 5,
        "enable_summary": True, "enable_script": True,
        "enable_script_de": True, "enable_brief": True,
    }
    pipeline = _pipeline(store)
    llm = _CapturingLLM()
    asyncio.run(pipeline._analyze(run_id, interest, llm))
    assert "Editorial scope: Climate policy." in _text(llm.calls[0])

    store.insert_theme(
        run_id=run_id,
        title="Climate Theme",
        description="Climate theme description.",
        source_article_ids=[1],
        order_index=0,
    )
    llm.calls.clear()
    asyncio.run(pipeline._generate(run_id, interest, llm))
    asyncio.run(pipeline._brief(run_id, interest, llm))
    assert len(llm.calls) == 4
    for messages in llm.calls:
        assert "Editorial scope: Climate policy." in _text(messages)
