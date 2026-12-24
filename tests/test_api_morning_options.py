"""Morning-briefing option validation and recipient sparse API routes."""

# version: 0.1.0

from __future__ import annotations

import tomllib

import pytest

from newspipeline import config, sources
from newspipeline.web.app import create_app

from conftest import make_settings


@pytest.fixture
def api(isolated_config, store, tmp_path):
    config.save_settings(make_settings(1, tmp_path / "out"))
    app = create_app(store=store)
    app.testing = True
    return app.test_client()


def test_creation_defaults_and_round_trip(api, isolated_config):
    resp = api.post("/api/interests", json={"name": "Morning"})
    assert resp.status_code == 201
    created = resp.get_json()["interest"]
    assert created["enable_market_update"] is False
    assert created["market_comprehensiveness"] == "standard"
    assert created["market_instruments"] == []
    assert created["enable_intelligence_analysis"] is False
    assert created["intelligence_rapid_check"] is False
    assert created["editorial_scope"] == ""

    update = {
        "enable_market_update": True,
        "market_comprehensiveness": "detailed",
        "market_instruments": [" dax ", "eur_usd", "sp500"],
        "enable_intelligence_analysis": True,
        "intelligence_rapid_check": True,
        "editorial_scope": "  ruhr  ",
    }
    resp = api.put("/api/interests/Morning", json=update)
    assert resp.status_code == 200
    updated = resp.get_json()["interest"]
    assert updated["enable_market_update"] is True
    assert updated["market_comprehensiveness"] == "detailed"
    assert updated["market_instruments"] == ["dax", "eur_usd", "sp500"]
    assert updated["enable_intelligence_analysis"] is True
    assert updated["intelligence_rapid_check"] is True
    assert updated["editorial_scope"] == "ruhr"

    got = api.get("/api/interests/Morning").get_json()["interest"]
    for key in update:
        assert got[key] == updated[key]

    with isolated_config.SETTINGS_PATH.open("rb") as fh:
        stored = tomllib.load(fh)
    persisted = next(i for i in stored["interests"] if i["name"] == "Morning")
    assert persisted["enable_market_update"] is True
    assert persisted["market_comprehensiveness"] == "detailed"
    assert persisted["market_instruments"] == ["dax", "eur_usd", "sp500"]
    assert persisted["enable_intelligence_analysis"] is True
    assert persisted["intelligence_rapid_check"] is True
    assert persisted["editorial_scope"] == "ruhr"


def test_morning_option_boundaries_accept_limits(api):
    assert api.post("/api/interests", json={"name": "X"}).status_code == 201
    instruments = [f"instrument-{index}" for index in range(50)]
    resp = api.put("/api/interests/X", json={
        "market_instruments": instruments,
        "editorial_scope": "x" * 500,
    })
    assert resp.status_code == 200
    interest = resp.get_json()["interest"]
    assert interest["market_instruments"] == instruments
    assert interest["editorial_scope"] == "x" * 500


@pytest.mark.parametrize("payload,fragment", [
    ({"enable_market_update": "yes"}, "enable_market_update"),
    ({"enable_market_update": 1}, "enable_market_update"),
    ({"enable_intelligence_analysis": "no"}, "enable_intelligence_analysis"),
    ({"intelligence_rapid_check": 0}, "intelligence_rapid_check"),
    ({"market_comprehensiveness": "verbose"}, "market_comprehensiveness"),
    ({"market_comprehensiveness": 5}, "market_comprehensiveness"),
    ({"market_comprehensiveness": ["concise"]}, "market_comprehensiveness"),
    ({"market_instruments": "dax"}, "market_instruments"),
    ({"market_instruments": 5}, "market_instruments"),
    ({"market_instruments": None}, "market_instruments"),
    ({"market_instruments": ["dax", ""]}, "market_instruments"),
    ({"market_instruments": ["dax", "   "]}, "market_instruments"),
    ({"market_instruments": ["dax", 3]}, "market_instruments"),
    ({"market_instruments": ["dax", "dax"]}, "market_instruments"),
    ({"market_instruments": ["dax", " dax "]}, "market_instruments"),
    ({"market_instruments": [f"instrument-{i}" for i in range(51)]}, "market_instruments"),
    ({"editorial_scope": 5}, "editorial_scope"),
    ({"editorial_scope": ["ruhr"]}, "editorial_scope"),
    ({"editorial_scope": "x" * 501}, "editorial_scope"),
])
def test_new_option_validation_errors(api, payload, fragment):
    # Duplicates must be rejected, never silently deduplicated.
    assert api.post("/api/interests", json={"name": "X"}).status_code == 201
    before = config.load_settings()
    resp = api.put("/api/interests/X", json=payload)
    assert resp.status_code == 400
    assert fragment in resp.get_json()["error"]
    assert config.load_settings() == before


def test_recipient_sparse_new_options_inherit_and_reset(isolated_config, store, tmp_path):
    settings = {
        **make_settings(1, tmp_path / "out"),
        "recipient_defaults": {
            "interest_defaults": {
                "enable_market_update": True,
                "market_comprehensiveness": "detailed",
                "market_instruments": ["dax", "brent"],
                "enable_intelligence_analysis": True,
                "intelligence_rapid_check": True,
                "editorial_scope": "markets",
            },
            "interests": [{"name": "Markets"}],
        },
        "recipients": [
            {"id": "alice", "interest_defaults": {"market_comprehensiveness": "concise"}},
            {"id": "bob", "parent": "alice"},
        ],
    }
    config.save_settings(settings)
    app = create_app(store=store)
    app.testing = True
    api = app.test_client()

    inherited = api.get("/api/recipients/bob/interests/Markets").get_json()["interest"]
    assert inherited["enable_market_update"] is True
    assert inherited["market_comprehensiveness"] == "concise"
    assert inherited["market_instruments"] == ["dax", "brent"]
    assert inherited["enable_intelligence_analysis"] is True
    assert inherited["intelligence_rapid_check"] is True
    assert inherited["editorial_scope"] == "markets"

    override = {
        "market_instruments": [" us_10y ", "gold"],
        "enable_intelligence_analysis": False,
        "editorial_scope": "custom",
    }
    resp = api.put("/api/recipients/bob/interests/Markets", json=override)
    assert resp.status_code == 200
    raw_bob = next(i for i in config.load_settings()["recipients"][1]["interests"]
                   if i["name"] == "Markets")
    assert set(raw_bob) == {"name", "market_instruments", "enable_intelligence_analysis",
                            "editorial_scope"}
    assert raw_bob["market_instruments"] == ["us_10y", "gold"]

    effective = api.get("/api/recipients/bob/interests/Markets").get_json()["interest"]
    assert effective["market_instruments"] == ["us_10y", "gold"]
    assert effective["enable_intelligence_analysis"] is False
    assert effective["editorial_scope"] == "custom"
    assert effective["market_comprehensiveness"] == "concise"
    assert effective["enable_market_update"] is True

    alice = api.get("/api/recipients/alice/interests/Markets").get_json()["interest"]
    assert alice["market_instruments"] == ["dax", "brent"]
    assert alice["enable_intelligence_analysis"] is True
    assert alice["editorial_scope"] == "markets"

    resp = api.put("/api/recipients/bob/interests/Markets",
                   json={"inherit": ["market_instruments"]})
    assert resp.status_code == 200
    reset = api.get("/api/recipients/bob/interests/Markets").get_json()["interest"]
    assert reset["market_instruments"] == ["dax", "brent"]
    assert reset["enable_intelligence_analysis"] is False
    assert reset["editorial_scope"] == "custom"
    raw_bob = next(i for i in config.load_settings()["recipients"][1]["interests"]
                   if i["name"] == "Markets")
    assert "market_instruments" not in raw_bob

    before = config.load_settings()
    for payload in (
        {"editorial_scope": "changed", "market_instruments": ["dax", "dax"]},
        {"market_comprehensiveness": "verbose"},
        {"enable_market_update": "yes"},
        {"editorial_scope": "x" * 501},
    ):
        resp = api.put("/api/recipients/bob/interests/Markets", json=payload)
        assert resp.status_code == 400
        assert config.load_settings() == before


def test_recipient_source_catalog_enable_disable(api):
    resp = api.post("/api/recipients", json={
        "id": "alice",
        "interests": [{"name": "Tech"}],
    })
    assert resp.status_code == 201
    base = "/api/recipients/alice/interests/Tech/sources"

    resp = api.post(base, json={"source_id": "bbc"})
    assert resp.status_code == 201
    feeds = resp.get_json()["feeds"]
    assert len(feeds) == 1
    bbc = feeds[0]
    entry = sources.catalog_entry("bbc")
    assert bbc["source_id"] == "bbc"
    assert bbc["name"] == entry.name
    assert bbc["url"] == entry.feed_url
    assert bbc["country"] == "United Kingdom"
    assert bbc["status"] == "public_service"
    assert bbc["content_type"] == "news_reporting"
    assert bbc["syndication"] == "original"
    for field in sources.METADATA_FIELDS:
        assert field in bbc

    effective = api.get("/api/recipients/alice/interests/Tech").get_json()["interest"]
    assert effective["feeds"] == feeds
    raw = next(i for i in config.load_settings()["recipients"][0]["interests"]
               if i["name"] == "Tech")
    assert raw["feeds"] == feeds

    before = config.load_settings()
    again = api.post(base, json={"source_id": "bbc"})
    assert again.status_code == 409
    assert "already enabled" in again.get_json()["error"]
    assert config.load_settings() == before

    no_url = api.post(base, json={"source_id": "reuters"})
    assert no_url.status_code == 400
    assert "no feed URL" in no_url.get_json()["error"]
    assert api.post(base, json={"source_id": "nope"}).status_code == 404
    assert api.post(base, json={}).status_code == 400
    assert api.post(base, json={"source_id": 5}).status_code == 400
    assert api.post(base, json={"source_id": "bbc", "extra": 1}).status_code == 400
    assert api.post("/api/recipients/ghost/interests/Tech/sources",
                    json={"source_id": "bbc"}).status_code == 404
    assert api.post("/api/recipients/alice/interests/Nope/sources",
                    json={"source_id": "bbc"}).status_code == 404
    assert len(config.load_settings()["recipients"][0]["interests"][0]["feeds"]) == 1

    resp = api.post(base, json={"source_id": "tagesschau"})
    assert resp.status_code == 201
    assert [f["source_id"] for f in resp.get_json()["feeds"]] == ["bbc", "tagesschau"]

    resp = api.delete(base + "/bbc")
    assert resp.status_code == 200
    remaining = resp.get_json()["feeds"]
    assert [f["source_id"] for f in remaining] == ["tagesschau"]
    raw = next(i for i in config.load_settings()["recipients"][0]["interests"]
               if i["name"] == "Tech")
    assert [f["source_id"] for f in raw["feeds"]] == ["tagesschau"]
    assert api.delete(base + "/bbc").status_code == 404
    assert api.delete("/api/recipients/ghost/interests/Tech/sources/tagesschau").status_code == 404
    assert api.delete("/api/recipients/alice/interests/Nope/sources/tagesschau").status_code == 404
    resp = api.delete(base + "/tagesschau")
    assert resp.status_code == 200
    assert resp.get_json()["feeds"] == []
