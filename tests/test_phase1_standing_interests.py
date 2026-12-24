"""Phase 1 standing interests, new defaults, paused state, seed-phase1 CLI."""

# version: 0.1.0

from __future__ import annotations

import tomllib

from newspipeline import cli, config
from newspipeline.recipients import INTEREST_DEFAULTS
from newspipeline.scheduler import is_paused
from newspipeline.sources import (
    DEFAULT_MARKET_INSTRUMENTS,
    METADATA_FIELDS,
    build_standing_interests,
    catalog_by_scope,
)

from conftest import make_settings


def test_defaults_include_new_interest_keys():
    assert INTEREST_DEFAULTS["editorial_scope"] == ""
    assert INTEREST_DEFAULTS["enable_market_update"] is False
    assert INTEREST_DEFAULTS["market_comprehensiveness"] == "standard"
    assert INTEREST_DEFAULTS["market_instruments"] == []
    assert INTEREST_DEFAULTS["enable_intelligence_analysis"] is False
    assert INTEREST_DEFAULTS["intelligence_rapid_check"] is False


def test_standing_interests_are_four_independent_scopes():
    interests = build_standing_interests()
    assert [i["name"] for i in interests] == [
        "Ruhr area", "Germany", "Geopolitics", "Markets",
    ]
    assert [i["editorial_scope"] for i in interests] == [
        "ruhr", "germany", "geopolitics", "markets",
    ]

    urls_by_scope = {}
    for interest in interests:
        scope = interest["editorial_scope"]
        assert interest["delivery"] == ["file"]
        assert interest["enable_intelligence_analysis"] is False
        assert interest["intelligence_rapid_check"] is False
        assert interest["feeds"], f"{scope} has no feeds"
        scope_urls = {e.feed_url for e in catalog_by_scope(scope) if e.feed_url}
        for feed in interest["feeds"]:
            assert feed["url"] in scope_urls
            assert feed["url"].startswith(("http://", "https://"))
            for field in ("name", "url", "category", *METADATA_FIELDS):
                assert field in feed
            assert feed["source_id"] and feed["country"] and feed["region"]
        urls = [f["url"] for f in interest["feeds"]]
        assert len(urls) == len(set(urls))
        urls_by_scope[scope] = set(urls)
        # Every default key is present (merged over INTEREST_DEFAULTS).
        assert set(INTEREST_DEFAULTS) <= set(interest)

    assert urls_by_scope["ruhr"].isdisjoint(urls_by_scope["germany"])
    assert urls_by_scope["ruhr"].isdisjoint(urls_by_scope["geopolitics"])
    assert urls_by_scope["germany"].isdisjoint(urls_by_scope["geopolitics"])

    by_name = {i["name"]: i for i in interests}
    markets = by_name["Markets"]
    assert markets["enable_market_update"] is True
    assert markets["market_comprehensiveness"] == "standard"
    assert markets["market_instruments"] == list(DEFAULT_MARKET_INSTRUMENTS)
    for name in ("Ruhr area", "Germany", "Geopolitics"):
        assert by_name[name]["enable_market_update"] is False
        assert by_name[name]["market_instruments"] == []


def test_is_paused_accounts_for_new_deliverables():
    assert not is_paused({"enable_market_update": True})
    assert not is_paused({"enable_intelligence_analysis": True})
    assert not is_paused({"enable_script_de": True})
    assert is_paused({"enabled": False, "enable_summary": True})
    assert is_paused({
        "enable_summary": False, "enable_script": False,
        "enable_script_de": False, "enable_brief": False,
        "enable_market_update": False, "enable_intelligence_analysis": False,
    })
    assert is_paused({})


def test_seed_phase1_adds_missing_and_is_idempotent(isolated_config, tmp_path, capsys):
    settings = make_settings(1, tmp_path / "out")
    settings["interests"] = [{
        "name": "Custom",
        "enable_summary": True,
        "target_summary_words": 123,
        "feeds": [{"name": "C", "url": "https://example.com/c", "category": ""}],
    }]
    config.save_settings(settings)

    assert cli._cmd_seed_phase1() == 0
    out = capsys.readouterr().out
    for name in ("Ruhr area", "Germany", "Geopolitics", "Markets"):
        assert f"added: {name}" in out

    with config.SETTINGS_PATH.open("rb") as fh:
        persisted = tomllib.load(fh)
    names = [i["name"] for i in persisted["interests"]]
    assert names == ["Custom", "Ruhr area", "Germany", "Geopolitics", "Markets"]
    custom = persisted["interests"][0]
    assert custom["target_summary_words"] == 123
    assert custom["feeds"][0]["url"] == "https://example.com/c"
    seeded = {i["name"]: i for i in persisted["interests"][1:]}
    assert seeded["Markets"]["enable_market_update"] is True
    assert seeded["Ruhr area"]["editorial_scope"] == "ruhr"
    assert seeded["Geopolitics"]["feeds"]

    before = config.SETTINGS_PATH.read_text(encoding="utf-8")
    assert cli._cmd_seed_phase1() == 0
    out = capsys.readouterr().out
    assert "phase 1 interests already present" in out
    assert config.SETTINGS_PATH.read_text(encoding="utf-8") == before


def test_seed_phase1_does_not_overwrite_existing_standing_name(isolated_config, tmp_path):
    settings = make_settings(1, tmp_path / "out")
    settings["interests"] = [{
        "name": "Markets",
        "enable_summary": True,
        "target_summary_words": 77,
        "feeds": [],
    }]
    config.save_settings(settings)
    assert cli._cmd_seed_phase1() == 0
    with config.SETTINGS_PATH.open("rb") as fh:
        persisted = tomllib.load(fh)
    names = [i["name"] for i in persisted["interests"]]
    assert names == ["Markets", "Ruhr area", "Germany", "Geopolitics"]
    assert persisted["interests"][0]["target_summary_words"] == 77
    assert "enable_market_update" not in persisted["interests"][0]
