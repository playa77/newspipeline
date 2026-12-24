"""Source metadata persistence, feed validation, catalog API, attribution."""

# version: 0.1.0

from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

from newspipeline import compose, config, email_layout, sources
from newspipeline.document import Document, Paragraph, Section, Source
from newspipeline.pipeline import Pipeline
from newspipeline.store import Store
from newspipeline.web.app import create_app

from conftest import make_interest, make_settings
from test_scoped_store import legacy_database


@pytest.fixture
def api(isolated_config, store, tmp_path):
    config.save_settings(make_settings(1, tmp_path / "out"))
    app = create_app(store=store)
    app.testing = True
    return app.test_client()


INTEREST = {
    "name": "Tech",
    "start_time": "06:30",
    "interval_hours": 12,
    "max_themes": 3,
    "delivery": ["file"],
}


class _StubStore:
    """Minimal stand-in for Store.get_articles_by_ids."""

    def __init__(self, articles):
        self._articles = articles

    def get_articles_by_ids(self, run_id, article_ids):
        return [self._articles[i - 1] for i in article_ids if 1 <= i <= len(self._articles)]


def _article(**overrides):
    base = {
        "title": "T",
        "url": "http://example.test/a",
        "feed_name": "Feed",
        "published_at": "2026-12-23T06:00:00+00:00",
    }
    base.update(overrides)
    return base


def _create_interest(api):
    resp = api.post("/api/interests", json=INTEREST)
    assert resp.status_code == 201


def _run_pipeline(store, settings, interest):
    pipeline = Pipeline(store=store, settings=settings, api_key="test-key")
    return asyncio.run(pipeline.run(interest))


def test_source_with_type_round_trips_and_renders():
    source = Source(
        "T", "https://x", publisher="BBC", date="2026-12-23",
        source_type="news_reporting",
    )
    assert Source.from_dict(source.to_dict()) == source
    assert source.to_dict()["source_type"] == "news_reporting"
    assert source.attribution == "BBC, 2026-12-23 — news_reporting"

    plain = Source("T", "https://x", "BBC", "2026-12-23")
    assert plain.source_type == ""
    assert plain.attribution == "BBC, 2026-12-23"
    assert Source.from_dict(plain.to_dict()) == plain

    doc = Document(
        headline="h",
        sections=(Section(blocks=(Paragraph("body"),), sources=(source,)),),
    )
    assert "BBC, 2026-12-23 — news_reporting" in doc.to_markdown()
    assert "news_reporting" in email_layout.render_html(doc)
    assert "news_reporting" in email_layout.render_text(doc)

    plain_doc = Document(
        headline="h",
        sections=(Section(blocks=(Paragraph("body"),), sources=(plain,)),),
    )
    assert "news_reporting" not in plain_doc.to_markdown()
    assert "BBC, 2026-12-23" in plain_doc.to_markdown()


def test_resolve_sources_reads_article_source_meta():
    articles = [
        _article(
            url="http://example.test/1",
            source_meta=json.dumps({"content_type": "official_statement", "status": "official"}),
        ),
        _article(url="http://example.test/2", source_meta=json.dumps({"status": "exile"})),
        _article(url="http://example.test/3", source_meta="{not json"),
        _article(url="http://example.test/4"),
    ]
    resolved = compose.resolve_sources(_StubStore(articles), 1, [1, 2, 3, 4])
    assert [s.source_type for s in resolved] == ["official_statement", "exile", "", ""]
    assert resolved[0].publisher == "Feed" and resolved[0].date == "2026-12-23"
    assert resolved[2].title == "T" and resolved[2].url == "http://example.test/3"


def test_store_persists_source_meta_and_migrates_old_articles(tmp_path):
    db = tmp_path / "new.db"
    store = Store(db)
    try:
        run = store.create_run("Tech")
        meta = json.dumps({"country": "Germany", "content_type": "news_reporting"})
        assert store.insert_article(
            run_id=run["id"], feed_name="feed", url="https://example.com/1",
            title="t", author=None,
            published_at="Sat, 08 Aug 2026 06:00:00 +0000",
            excerpt="e", content="c", content_status="full", source_meta=meta,
        )
        assert store.insert_article(
            run_id=run["id"], feed_name="feed", url="https://example.com/2",
            title="t2", author=None,
            published_at="Sat, 08 Aug 2026 06:00:00 +0000",
            excerpt="e", content="c", content_status="full",
        )
        rows = store.get_articles_for_run(run["id"])
        assert rows[0]["source_meta"] == meta
        assert rows[1]["source_meta"] is None
    finally:
        store.close()

    # Additive migration: an already-scoped DB created without the column.
    scoped_path = tmp_path / "scoped.db"
    fresh = Store(scoped_path)
    fresh_run = fresh.create_run("Tech")
    fresh.insert_article(
        run_id=fresh_run["id"], feed_name="feed",
        url="https://example.com/old", title="old", author=None,
        published_at="Sat, 08 Aug 2026 06:00:00 +0000",
        excerpt="e", content="c", content_status="full",
        source_meta=json.dumps({"country": "Germany"}),
    )
    fresh.close()
    raw = sqlite3.connect(scoped_path)
    raw.execute("ALTER TABLE articles DROP COLUMN source_meta")
    raw.commit()
    raw.close()
    reopened = Store(scoped_path)
    try:
        columns = {r[1] for r in reopened._execute("PRAGMA table_info(articles)")}
        assert "source_meta" in columns
        old = reopened.get_articles_for_run(fresh_run["id"])[0]
        assert old["title"] == "old" and old["source_meta"] is None
    finally:
        reopened.close()

    # Legacy (pre-scope) database migration adds the column and preserves rows.
    legacy_path = tmp_path / "legacy.db"
    legacy_database(legacy_path)
    migrated = Store(legacy_path)
    try:
        columns = {r[1] for r in migrated._execute("PRAGMA table_info(articles)")}
        assert "source_meta" in columns
        old = migrated.get_articles_for_run(7)[0]
        assert old["id"] == 9 and old["source_meta"] is None
        assert migrated._execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        migrated.close()


def test_pipeline_scrape_stores_feed_metadata(
    isolated_config, fixture_server, store, tmp_path,
):
    settings = make_settings(fixture_server.server_port, tmp_path / "output")
    metadata_feed = {
        "name": "Metadata Feed",
        "url": f"http://127.0.0.1:{fixture_server.server_port}/feed.xml",
        "category": "",
        "country": "Germany",
        "region": "Europe",
        "language": "de",
        "ownership": "private",
        "affiliation": "",
        "status": "commercial",
        "content_type": "news_reporting",
        "syndication": "original",
        "source_id": "fixture",
    }
    meta_interest = make_interest(
        fixture_server.server_port, ["file"], name="meta", feeds=[metadata_feed],
    )
    plain_interest = make_interest(fixture_server.server_port, ["file"], name="plain")
    meta_run = _run_pipeline(store, settings, meta_interest)
    plain_run = _run_pipeline(store, settings, plain_interest)

    meta_articles = store.get_articles_for_run(meta_run)
    assert len(meta_articles) == 2
    expected = {
        "source_id": "fixture", "country": "Germany", "region": "Europe",
        "language": "de", "ownership": "private", "status": "commercial",
        "content_type": "news_reporting", "syndication": "original",
    }
    for article in meta_articles:
        assert json.loads(article["source_meta"]) == expected

    plain_articles = store.get_articles_for_run(plain_run)
    assert len(plain_articles) == 2
    assert all(a["source_meta"] is None for a in plain_articles)


def test_feed_metadata_validation_and_phase2_gate(api):
    _create_interest(api)
    payload = {
        "name": "Tagesschau",
        "url": "https://example.com/feed.xml",
        "category": "news",
        "country": " Germany ",
        "region": "Europe",
        "language": "de",
        "ownership": "public",
        "affiliation": "ARD",
        "status": "public_service",
        "content_type": "news_reporting",
        "syndication": "original",
        "source_id": "tagesschau",
    }
    resp = api.post("/api/interests/Tech/feeds", json=payload)
    assert resp.status_code == 201
    feed = resp.get_json()["feeds"][0]
    assert feed["country"] == "Germany"
    for field in sources.METADATA_FIELDS:
        assert field in feed
    assert feed["status"] == "public_service"
    assert feed["content_type"] == "news_reporting"

    minimal = api.post(
        "/api/interests/Tech/feeds",
        json={"name": "Plain", "url": "https://example.com/plain"},
    )
    assert minimal.status_code == 201
    plain = minimal.get_json()["feeds"][-1]
    assert plain["category"] == ""
    assert all(plain[field] == "" for field in sources.METADATA_FIELDS)

    for field, bad in (
        ("status", "biased"),
        ("content_type", "tweet"),
        ("syndication", "reposted"),
    ):
        resp = api.post(
            "/api/interests/Tech/feeds",
            json={"name": "Bad", "url": f"https://example.com/{field}", field: bad},
        )
        assert resp.status_code == 400
        assert field in resp.get_json()["error"]

    resp = api.post(
        "/api/interests/Tech/feeds",
        json={"name": "Bad", "url": "https://example.com/num", "country": 5},
    )
    assert resp.status_code == 400 and "country" in resp.get_json()["error"]

    for key, value in (("source_kind", "x"), ("platform", "YouTube"), ("source_type", "X")):
        resp = api.post(
            "/api/interests/Tech/feeds",
            json={"name": "Social", "url": "https://example.com/s", key: value},
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == (
            "X and YouTube source ingestion is Phase 2 and not enabled"
        )

    resp = api.post(
        "/api/interests/Tech/feeds",
        json={"name": "Weird", "url": "https://example.com/w", "bogus": "nope"},
    )
    assert resp.status_code == 400
    assert "unknown feed field" in resp.get_json()["error"]
    assert len(config.load_settings()["interests"][0]["feeds"]) == 2


def test_source_catalog_api_and_enable_disable(api):
    _create_interest(api)
    resp = api.get("/api/source-catalog")
    assert resp.status_code == 200
    catalog = resp.get_json()["sources"]
    assert len(catalog) == len(sources.CATALOG)
    entry = next(e for e in catalog if e["id"] == "bbc")
    assert entry["country"] == "United Kingdom"
    assert entry["status"] == "public_service"
    assert entry["content_type"] == "news_reporting"
    assert entry["syndication"] == "original"
    expected_keys = {
        "id", "name", "country", "region", "language", "ownership",
        "affiliation", "status", "content_type", "syndication",
        "scopes", "feed_url", "category",
    }
    for item in catalog:
        assert set(item) == expected_keys
        assert not {"credibility", "quality_tier", "bias", "score"} & set(item)

    filtered = api.get("/api/source-catalog?scope=geopolitics").get_json()["sources"]
    assert filtered and all("geopolitics" in item["scopes"] for item in filtered)
    assert len(filtered) == len(sources.catalog_dicts("geopolitics"))
    assert api.get("/api/source-catalog?scope=atlantis").status_code == 400

    resp = api.post("/api/interests/Tech/sources", json={"source_id": "bbc"})
    assert resp.status_code == 201
    feeds = resp.get_json()["feeds"]
    assert len(feeds) == 1
    bbc_feed = feeds[0]
    assert bbc_feed["source_id"] == "bbc"
    assert bbc_feed["url"] == entry["feed_url"]
    assert bbc_feed["country"] == "United Kingdom"
    assert bbc_feed["status"] == "public_service"

    again = api.post("/api/interests/Tech/sources", json={"source_id": "bbc"})
    assert again.status_code == 409
    assert "already enabled" in again.get_json()["error"]

    resp = api.delete("/api/interests/Tech/sources/bbc")
    assert resp.status_code == 200
    assert resp.get_json()["feeds"] == []
    assert api.delete("/api/interests/Tech/sources/bbc").status_code == 404

    resp = api.post("/api/interests/Tech/sources", json={"source_id": "reuters"})
    assert resp.status_code == 400
    assert "no feed URL" in resp.get_json()["error"]
    assert api.post("/api/interests/Tech/sources", json={"source_id": "nope"}).status_code == 404
