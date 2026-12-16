"""Tests for cross-source article sampling in the analyze stage.

The analyze prompt must see articles from every feed of an interest, not
just the first feed's entries, and theme source indices must keep resolving
to the correct article after balanced sampling.
"""

# version: 0.1.0

import asyncio
import json

from newspipeline.pipeline import Pipeline, _select_analysis_articles


def _article(feed: str, n: int) -> dict:
    return {
        "feed_name": feed,
        "url": f"https://example.test/{feed}/{n}",
        "title": f"{feed} article {n}",
        "content": "body text",
        "excerpt": "excerpt",
    }


def test_selection_round_robins_across_feeds():
    articles = (
        [_article("feed-a", n) for n in range(1, 21)]
        + [_article("feed-b", n) for n in range(1, 11)]
        + [_article("feed-c", n) for n in range(1, 6)]
    )
    selected = _select_analysis_articles(articles, 30)

    assert len(selected) == 30
    counts = {}
    for _, article in selected:
        counts[article["feed_name"]] = counts.get(article["feed_name"], 0) + 1
    # Every feed is represented; the oversized first feed cannot crowd out
    # the smaller feeds (the old prefix slice produced 20/10/0).
    assert counts == {"feed-a": 15, "feed-b": 10, "feed-c": 5}
    # Positions are original 1-based run positions, not renumbered.
    positions = {position for position, _ in selected}
    assert positions == set(range(1, 16)) | set(range(21, 36))
    assert any(position > 30 for position in positions)


def test_selection_keeps_all_articles_when_below_limit():
    articles = [_article("feed-a", 1), _article("feed-a", 2),
                _article("feed-b", 1)]
    selected = _select_analysis_articles(articles, 30)
    assert [position for position, _ in selected] == [1, 3, 2]
    assert {a["url"] for _, a in selected} == {a["url"] for a in articles}


def test_selection_handles_zero_limit():
    assert _select_analysis_articles([_article("feed-a", 1)], 0) == []


def test_analyze_default_scan_limit_is_64(store):
    run_id = store.create_run("g")["id"]
    feeds = ("feed-a", "feed-b", "feed-c", "feed-d")
    for feed in feeds:
        for n in range(1, 26):
            store.insert_article(
                run_id=run_id, feed_name=feed,
                url=f"https://example.test/{feed}/{n}",
                title=f"{feed} article {n}", author=None, published_at="",
                excerpt="excerpt", content="body text", content_status="full",
            )

    class _CaptureLLM:
        def __init__(self):
            self.messages = None

        async def chat_completion(self, **kwargs):
            self.messages = kwargs["messages"]
            return "[]"

        async def close(self):
            pass

    llm = _CaptureLLM()
    pipeline = Pipeline(store=store, settings={"global": {}}, api_key="k")
    # No max_themes_source_articles override: the per-interest default applies.
    interest = {"name": "g", "feeds": [], "max_themes": 5}
    asyncio.run(pipeline._analyze(run_id, interest, llm))

    prompt = llm.messages[-1]["content"]
    assert prompt.count("Feed: ") == 64
    for feed in feeds:
        assert prompt.count(f"Feed: {feed}") == 16


def test_analyze_prompt_samples_all_feeds_and_preserves_sources(store):
    run_id = store.create_run("g")["id"]
    feeds = ("feed-a", "feed-b", "feed-c")
    for feed in feeds:
        for n in range(1, 13):
            store.insert_article(
                run_id=run_id, feed_name=feed,
                url=f"https://example.test/{feed}/{n}",
                title=f"{feed} article {n}", author=None, published_at="",
                excerpt="excerpt", content="body text", content_status="full",
            )

    class _CaptureLLM:
        def __init__(self):
            self.messages = None
            self.kwargs = None

        async def chat_completion(self, **kwargs):
            self.messages = kwargs["messages"]
            self.kwargs = kwargs
            return json.dumps([{
                "title": "Cross-source story",
                "description": "Synthesized from all three feeds.",
                "article_indices": [1, 13, 25],
            }])

        async def close(self):
            pass

    llm = _CaptureLLM()
    pipeline = Pipeline(
        store=store, settings={"global": {}}, api_key="k",
    )
    interest = {
        "name": "g", "feeds": [], "max_themes": 5,
        "max_themes_source_articles": 9,
    }
    asyncio.run(pipeline._analyze(run_id, interest, llm))

    prompt = llm.messages[-1]["content"]
    assert llm.kwargs["max_tokens"] == 64000
    for feed in feeds:
        assert prompt.count(f"Feed: {feed}") == 3
    # Original run positions are used as labels, including positions > limit.
    assert "[1]" in prompt and "[13]" in prompt and "[25]" in prompt
    # The fourth article of feed-a (position 4) is outside the 9-article sample.
    assert "https://example.test/feed-a/4" not in prompt
    assert "https://example.test/feed-b/1" in prompt
    assert "https://example.test/feed-c/1" in prompt

    themes = store.get_themes_for_run(run_id)
    assert len(themes) == 1
    assert json.loads(themes[0]["source_article_ids"]) == [1, 13, 25]
    resolved = store.get_articles_by_ids(run_id, [1, 13, 25])
    assert [a["url"] for a in resolved] == [
        "https://example.test/feed-a/1",
        "https://example.test/feed-b/1",
        "https://example.test/feed-c/1",
    ]
