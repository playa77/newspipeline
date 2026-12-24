"""Markets market-update deliverable core: data, validation, documents, stage.

Hermetic tests: fixture HTTP market providers/LLM where needed, pure parser
tests with in-memory payloads, and an isolated Store for persistence.
"""

# version: 0.1.2

from __future__ import annotations

import asyncio
import copy
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from newspipeline import compose, market, market_compose, prompts_market, sources
from newspipeline.document import Bullets, Document, Paragraph
from newspipeline.pipeline import Pipeline

from conftest import make_interest, make_settings


FIXED_NOW = datetime(2026, 8, 8, 12, 0, tzinfo=UTC)


class _FakeLLM:
    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.calls = []

    async def chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        if self.responses:
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return json.dumps(_valid_payload())

    async def close(self):
        pass


def _point_market_endpoints(monkeypatch, port):
    monkeypatch.setattr(
        market, "ECB_HIST_URL", f"http://127.0.0.1:{port}/market/ecb-hist.xml"
    )
    monkeypatch.setattr(
        market,
        "FRED_CSV_URL_TEMPLATE",
        f"http://127.0.0.1:{port}/market/fred/{{series}}.csv",
    )
    monkeypatch.setattr(
        market,
        "STOOQ_CSV_URL_TEMPLATE",
        f"http://127.0.0.1:{port}/market/stooq/{{symbol}}.csv",
    )
    monkeypatch.setattr(market, "REQUEST_MIN_GAP_SECONDS", 0.0)


def _obs(
    instrument_id,
    value,
    previous_value="",
    change="",
    change_percent="",
    *,
    stale=False,
    delayed=True,
    delay_label="delayed — 1 day old relative to 2026-08-08",
    observed_at="2026-08-07",
    comparison_period="vs previous observation (2026-08-06)",
    source_name="Fixture Source",
    source_url="https://fixture.test/source",
    market_status="end-of-day close (commercial data vendor, delayed)",
):
    instrument = market.INSTRUMENTS[instrument_id]
    return market.Observation(
        instrument_id=instrument_id,
        label=instrument.label,
        asset_class=instrument.asset_class,
        region=instrument.region,
        unit=instrument.unit,
        value=value,
        previous_value=previous_value,
        change=change,
        change_percent=change_percent,
        comparison_period=comparison_period,
        observed_at=observed_at,
        retrieved_at="2026-08-08T12:00:00+00:00",
        source_name=source_name,
        source_url=source_url,
        market_status=market_status,
        delayed=delayed,
        stale=stale,
        delay_label=delay_label,
    )


def _sample_observations():
    return [
        _obs("dax", "19242.10", "19000.00", "+242.10", "+1.27%"),
        _obs("euro_stoxx_50", "4960.00", "4950.00", "+10.00", "+0.20%"),
        _obs("eur_usd", "1.1025", "1.1000", "+0.0025", "+0.23%",
             source_name="European Central Bank",
             source_url=market.ECB_HIST_URL,
             market_status="daily reference rate (not real-time)"),
        _obs("eur_gbp", "0.8550", "0.8500", "+0.0050", "+0.59%"),
        _obs("us_10y", "4.30", "4.22", "+0.08 pp", "",
             source_name="FRED, Federal Reserve Bank of St. Louis",
             source_url="https://fred.stlouisfed.org/series/DGS10",
             market_status="official series (end-of-day, delayed)"),
        _obs("us_2y", "4.06", "4.00", "+0.06 pp", ""),
        _obs("brent", "74.50", "72.00", "+2.50", "+3.47%"),
        _obs("wti", "70.20", "68.00", "+2.20", "+3.24%"),
        _obs(
            "gold",
            "2010.00",
            "2000.00",
            "+10.00",
            "+0.50%",
            stale=True,
            delayed=True,
            delay_label="stale — 10 days old (older than 4-day threshold)",
            observed_at="2026-07-29",
            comparison_period="vs previous observation (2026-07-28)",
        ),
        _obs("bitcoin", "92600.00", "90000.00", "+2600.00", "+2.89%"),
    ]


def _sample_articles():
    return [
        {
            "id": 1,
            "title": "Capacity report",
            "url": "https://current.test/a1",
            "feed_name": "Fixture Wire",
            "published_at": "2026-08-08T06:00:00+00:00",
            "excerpt": "Excerpt about capacity.",
            "content": "The ministry said capacity rose 12 percent in July 2026.",
            "source_meta": json.dumps(
                {"content_type": "news_reporting", "status": "commercial"}
            ),
        }
    ]


def _valid_payload():
    return {
        "headline": "DAX at 19,242.10 points as EUR/USD trades at 1.1025",
        "deck": "Cross-asset update; US 10Y yield at 4.30%.",
        "headline_points": [
            "DAX advanced +242.10 points (+1.27%).",
            "EUR/USD at 1.1025, up 0.0025.",
        ],
        "key_moves": [
            {
                "text": "DAX gained 1.27%",
                "observation_ids": ["dax"],
                "explanation": "Possible explanation: firmer risk appetite.",
            }
        ],
        "commentary": [
            "US 10-year yield rose 0.08 pp to 4.30%.",
            "Capacity rose 12 percent in July 2026.",
        ],
        "regional_movements": ["Europe: DAX higher."],
        "economic_releases": ["Capacity report released."],
        "day_ahead": ["Watch ECB communication."],
        "cross_asset_interactions": ["Higher yields may support EUR."],
        "alternative_explanations": ["Move could reflect month-end flows."],
        "watchlist": ["ECB communication."],
        "caveats": ["End-of-day data."],
        "article_ids": [1],
    }


def _section(doc, heading):
    for section in doc.sections:
        if section.heading == heading:
            return section
    raise AssertionError(f"missing section {heading!r}")


def _section_text(section):
    parts = []
    for block in section.blocks:
        if isinstance(block, Paragraph):
            parts.append(block.text)
        elif isinstance(block, Bullets):
            parts.extend(block.items)
    return " ".join(parts)


def _saved_market_document(store, run_id):
    row = store.get_market_update_for_run(run_id)
    assert row is not None
    data = json.loads(row["content"])
    return row, data, Document.from_dict(data)


# ---- parsers ---------------------------------------------------------------


def test_ecb_fred_stooq_parsers_compute_changes_and_labels():
    ecb_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
        xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
      <Cube>
        <Cube time="2026-08-06">
          <Cube currency="USD" rate="1.1000"/>
          <Cube currency="JPY" rate="170.00"/>
        </Cube>
        <Cube time="2026-08-07">
          <Cube currency="USD" rate="1.1025"/>
          <Cube currency="JPY" rate="171.50"/>
          <Cube currency="GBP" rate="0.8550"/>
        </Cube>
      </Cube>
    </gesmes:Envelope>"""
    ecb = market.parse_ecb_history(
        ecb_xml, ["eur_usd", "eur_gbp", "eur_jpy"], now=FIXED_NOW
    )
    by_id = {o.instrument_id: o for o in ecb}
    usd = by_id["eur_usd"]
    assert usd.value == "1.1025"
    assert usd.previous_value == "1.1000"
    assert usd.change == "+0.0025"
    assert usd.change_percent == "+0.23%"
    assert usd.comparison_period == "vs previous reference rate (2026-08-06)"
    assert usd.observed_at == "2026-08-07"
    assert usd.source_name == "European Central Bank"
    assert usd.source_url == market.ECB_HIST_URL
    assert usd.market_status == "daily reference rate (not real-time)"
    assert usd.delayed is True and usd.stale is False
    assert usd.delay_label
    assert usd.unit == "units per EUR"

    # Only one available row for GBP: change unavailable + explicit disclosure.
    gbp = by_id["eur_gbp"]
    assert gbp.value == "0.8550"
    assert gbp.previous_value == ""
    assert gbp.change == ""
    assert gbp.change_percent == ""
    assert gbp.comparison_period == "no previous observation available"
    assert gbp.observed_at == "2026-08-07"
    assert gbp.delay_label

    jpy = by_id["eur_jpy"]
    assert jpy.change == "+1.50"
    assert jpy.change_percent == "+0.88%"

    assert usd.to_dict()["instrument_id"] == "eur_usd"
    assert set(usd.to_dict()) >= {
        "value", "change", "change_percent", "comparison_period",
        "observed_at", "retrieved_at", "market_status", "delayed",
        "stale", "delay_label",
    }

    # FRED: two most recent non-missing observations; rates use pp, no %.
    fred_csv = (
        "observation_date,DGS10\n"
        "2026-08-05,4.20\n"
        "2026-08-06,4.22\n"
        "2026-08-07,4.30\n"
    )
    dgs10 = market.parse_fred_csv(fred_csv, market.INSTRUMENTS["us_10y"], now=FIXED_NOW)
    assert dgs10 is not None
    assert dgs10.value == "4.30"
    assert dgs10.previous_value == "4.22"
    assert dgs10.change == "+0.08 pp"
    assert dgs10.change_percent == ""
    assert dgs10.unit == "%"
    assert dgs10.comparison_period == "vs previous observation (2026-08-06)"
    assert dgs10.source_name == "FRED, Federal Reserve Bank of St. Louis"
    assert dgs10.source_url == "https://fred.stlouisfed.org/series/DGS10"
    assert dgs10.market_status == "official series (end-of-day, delayed)"
    assert dgs10.delayed is True and dgs10.stale is False
    assert dgs10.delay_label and dgs10.observed_at == "2026-08-07"

    # Missing "." is skipped; the latest available row becomes current.
    missing_csv = (
        "observation_date,DGS10\n"
        "2026-08-05,4.20\n"
        "2026-08-06,4.22\n"
        "2026-08-07,.\n"
    )
    skipped = market.parse_fred_csv(missing_csv, market.INSTRUMENTS["us_10y"], now=FIXED_NOW)
    assert skipped is not None
    assert skipped.observed_at == "2026-08-06"
    assert skipped.value == "4.22"
    assert skipped.change == "+0.02 pp"

    # One valid row: no previous, explicit comparison disclosure.
    one_row = "observation_date,DGS10\n2026-08-07,4.30\n"
    single = market.parse_fred_csv(one_row, market.INSTRUMENTS["us_10y"], now=FIXED_NOW)
    assert single is not None
    assert single.previous_value == ""
    assert single.change == ""
    assert single.change_percent == ""
    assert single.comparison_period == "no previous observation available"

    # Malformed/empty FRED CSV is None.
    assert market.parse_fred_csv("", market.INSTRUMENTS["us_10y"], now=FIXED_NOW) is None
    assert market.parse_fred_csv(
        "not,a,valid,csv\n", market.INSTRUMENTS["us_10y"], now=FIXED_NOW
    ) is None

    # Stooq: Close column latest/previous.
    stooq_csv = (
        "Date,Open,High,Low,Close,Volume\n"
        "2026-08-06,18800,18900,18750,19000.00,1000\n"
        "2026-08-07,19000,19300,18950,19242.10,1200\n"
    )
    dax = market.parse_stooq_csv(stooq_csv, market.INSTRUMENTS["dax"], now=FIXED_NOW)
    assert dax is not None
    assert dax.value == "19242.10"
    assert dax.previous_value == "19000.00"
    assert dax.change == "+242.10"
    assert dax.change_percent == "+1.27%"
    assert dax.unit == "points"
    assert dax.comparison_period == "vs previous observation (2026-08-06)"
    assert dax.source_name == "Stooq"
    assert dax.source_url == "https://stooq.com/q/?s=^dax"
    assert (
        dax.market_status
        == "end-of-day close (commercial data vendor, delayed)"
    )
    assert dax.delayed is True and dax.stale is False
    assert dax.delay_label and dax.observed_at == "2026-08-07"

    one_stooq = (
        "Date,Open,High,Low,Close,Volume\n"
        "2026-08-07,19000,19300,18950,19242.10,1200\n"
    )
    one = market.parse_stooq_csv(one_stooq, market.INSTRUMENTS["dax"], now=FIXED_NOW)
    assert one is not None
    assert one.previous_value == ""
    assert one.change == ""
    assert one.comparison_period == "no previous observation available"
    assert market.parse_stooq_csv("", market.INSTRUMENTS["dax"], now=FIXED_NOW) is None
    assert market.parse_stooq_csv(
        "Date,Open,High,Low,Close,Volume\nbad,row\n",
        market.INSTRUMENTS["dax"],
        now=FIXED_NOW,
    ) is None


def test_staleness_thresholds():
    csv_text = (
        "Date,Open,High,Low,Close,Volume\n"
        "2026-08-07,100,101,99,100.00,10\n"
        "2026-08-08,101,102,100,101.00,10\n"
    )

    same_day = market.parse_stooq_csv(
        csv_text,
        market.INSTRUMENTS["dax"],
        now=datetime(2026, 8, 8, 9, 0, tzinfo=UTC),
    )
    assert same_day is not None
    assert same_day.delayed is False
    assert same_day.stale is False
    assert same_day.delay_label
    assert same_day.market_status

    delayed = market.parse_stooq_csv(
        csv_text,
        market.INSTRUMENTS["dax"],
        now=datetime(2026, 8, 9, 9, 0, tzinfo=UTC),
    )
    assert delayed is not None
    assert delayed.delayed is True
    assert delayed.stale is False
    assert delayed.delay_label
    assert "delayed" in delayed.delay_label.lower()

    at_threshold = market.parse_stooq_csv(
        csv_text,
        market.INSTRUMENTS["dax"],
        now=datetime(2026, 8, 12, 9, 0, tzinfo=UTC),  # 4 days old: not stale
    )
    assert at_threshold is not None
    assert at_threshold.delayed is True
    assert at_threshold.stale is False

    stale = market.parse_stooq_csv(
        csv_text,
        market.INSTRUMENTS["dax"],
        now=datetime(2026, 8, 13, 9, 0, tzinfo=UTC),  # 5 days old: stale
    )
    assert stale is not None
    assert stale.delayed is True
    assert stale.stale is True
    assert "stale" in stale.delay_label.lower()
    assert stale.market_status


# ---- catalog and collection ------------------------------------------------


def test_instrument_catalog_regions_asset_classes_and_defaults():
    assert market.REQUEST_MIN_GAP_SECONDS == 2.0
    assert market.STALE_AFTER_DAYS == 4
    assert (
        market.ECB_HIST_URL
        == "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
    )
    assert (
        market.FRED_CSV_URL_TEMPLATE
        == "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
    )
    assert (
        market.STOOQ_CSV_URL_TEMPLATE
        == "https://stooq.com/q/d/l/?s={symbol}&i=d"
    )
    for instrument_id in sources.DEFAULT_MARKET_INSTRUMENTS:
        assert instrument_id in market.INSTRUMENTS

    required_ids = {
        "dax", "euro_stoxx_50", "eur_usd", "eur_gbp", "eur_jpy", "eur_cny",
        "eur_inr", "eur_idr", "eur_myr", "eur_php", "eur_sgd", "eur_thb",
        "eur_krw", "eur_try", "eur_ils", "usd_rub", "us_10y", "us_2y",
        "us_30y", "us_10y_2y", "sp500", "nasdaq", "dow_jones", "vix",
        "brent", "wti", "gold", "bitcoin",
    }
    assert required_ids <= set(market.INSTRUMENTS)
    regions = {i.region for i in market.INSTRUMENTS.values()}
    assert {
        "Germany", "Europe", "North America", "Russia", "Middle East",
        "East Asia", "Southeast Asia", "South Asia",
    } <= regions
    asset_classes = {i.asset_class for i in market.INSTRUMENTS.values()}
    assert {"index", "rates", "fx", "commodity", "crypto"} <= asset_classes

    for instrument in market.INSTRUMENTS.values():
        assert instrument.id
        assert instrument.label
        assert instrument.unit
        assert instrument.provider in {"ecb", "fred", "stooq"}
        assert instrument.provider_ref
        assert isinstance(instrument.decimals, int) and instrument.decimals >= 0

    for instrument_id in (
        "eur_usd", "eur_gbp", "eur_jpy", "eur_cny", "eur_inr", "eur_idr",
        "eur_myr", "eur_php", "eur_sgd", "eur_thb", "eur_krw", "eur_try",
        "eur_ils",
    ):
        assert market.INSTRUMENTS[instrument_id].provider == "ecb"
        assert market.INSTRUMENTS[instrument_id].unit == "units per EUR"
    assert market.INSTRUMENTS["dax"].provider == "stooq"
    assert market.INSTRUMENTS["dax"].provider_ref == "^dax"
    assert market.INSTRUMENTS["euro_stoxx_50"].provider_ref == "^stx50"
    assert market.INSTRUMENTS["usd_rub"].provider == "fred"
    assert market.INSTRUMENTS["usd_rub"].provider_ref == "DEXRUS"
    assert market.INSTRUMENTS["us_10y"].provider_ref == "DGS10"
    assert market.INSTRUMENTS["us_2y"].provider_ref == "DGS2"
    assert market.INSTRUMENTS["us_30y"].provider_ref == "DGS30"
    assert market.INSTRUMENTS["us_10y_2y"].provider_ref == "T10Y2Y"
    assert market.INSTRUMENTS["us_10y_2y"].unit == "pp"
    assert market.INSTRUMENTS["us_10y"].unit == "%"
    assert market.INSTRUMENTS["sp500"].provider_ref == "SP500"
    assert market.INSTRUMENTS["brent"].provider_ref == "DCOILBRENTEU"
    assert market.INSTRUMENTS["gold"].provider_ref == "xauusd"
    assert market.INSTRUMENTS["bitcoin"].provider_ref == "btcusd"


def test_collect_observations_failure_discloses_unavailable_and_uses_politeness_gap(
    fixture_server, monkeypatch
):
    port = fixture_server.server_port
    _point_market_endpoints(monkeypatch, port)
    # One FRED series fails with HTTP 500, while ECB/Stooq remain healthy.
    monkeypatch.setattr(
        market,
        "FRED_CSV_URL_TEMPLATE",
        f"http://127.0.0.1:{port}/market/error/{{series}}.csv",
    )

    async def run():
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await market.collect_observations(
                client,
                ["dax", "dax", "eur_usd", "us_10y", "unknown_asset"],
                now=datetime.now(UTC),
            )

    result = asyncio.run(run())
    assert fixture_server.market_requests > 0
    assert [o.instrument_id for o in result.observations] == ["dax", "eur_usd"]
    by_reason = {item["instrument_id"]: item for item in result.unavailable}
    assert by_reason["unknown_asset"]["reason"] == "unknown instrument"
    assert "500" in by_reason["us_10y"]["reason"] or "HTTP" in by_reason["us_10y"]["reason"]
    assert by_reason["us_10y"]["label"]
    assert any("us_10y" in note or "DGS10" in note or "500" in note for note in result.notes)

    # With REQUEST_MIN_GAP_SECONDS monkeypatched to 0, multiple provider
    # requests should not incur the production 2-second spacing.
    monkeypatch.setattr(
        market,
        "FRED_CSV_URL_TEMPLATE",
        f"http://127.0.0.1:{port}/market/fred/{{series}}.csv",
    )
    import time

    async def timed_run():
        async with httpx.AsyncClient(timeout=10.0) as client:
            started = time.monotonic()
            res = await market.collect_observations(
                client, ["dax", "eur_usd", "us_10y"], now=datetime.now(UTC)
            )
            return res, time.monotonic() - started

    res, elapsed = asyncio.run(timed_run())
    assert len(res.observations) == 3
    assert elapsed < 1.5


# ---- selection, prompts, derived extras ------------------------------------


def test_concise_standard_detailed_substance():
    observations = _sample_observations()
    instrument_ids = [
        "dax", "euro_stoxx_50", "eur_usd", "eur_gbp", "us_10y", "us_2y",
        "brent", "wti", "gold", "bitcoin",
    ]

    concise, concise_notes = market.select_observations(
        observations, instrument_ids, "concise"
    )
    concise_ids = [o.instrument_id for o in concise]
    assert len(concise) <= 8
    # Primary configured instrument per asset class always included.
    assert {"dax", "eur_usd", "us_10y", "brent", "bitcoin"} <= set(concise_ids)
    # Significant moves included; tiny moves excluded.
    assert "us_2y" in concise_ids and "wti" in concise_ids
    assert "euro_stoxx_50" not in concise_ids
    assert "eur_gbp" not in concise_ids
    assert "gold" not in concise_ids
    assert concise_notes
    note_text = " ".join(concise_notes).lower()
    assert "concise" in note_text and "omitted" in note_text
    assert "euro_stoxx_50" in note_text

    standard, standard_notes = market.select_observations(
        observations, instrument_ids, "standard"
    )
    assert [o.instrument_id for o in standard] == instrument_ids
    assert standard_notes == []
    detailed, detailed_notes = market.select_observations(
        observations, instrument_ids, "detailed"
    )
    assert [o.instrument_id for o in detailed] == instrument_ids
    assert detailed_notes == []

    # Concise cap at 8 even with many significant moves.
    many_ids = [
        "dax", "euro_stoxx_50", "sp500", "nasdaq", "dow_jones",
        "eur_usd", "eur_gbp", "eur_jpy", "brent", "wti",
    ]
    many = [
        _obs(iid, "102.00", "100.00", "+2.00", "+2.00%") for iid in many_ids
    ]
    capped, capped_notes = market.select_observations(many, many_ids, "concise")
    assert len(capped) == 8
    assert any("omitted" in n.lower() for n in capped_notes)

    extras = market.derived_extras(observations)
    joined = " ".join(extras)
    assert "10Y–2Y spread:" in joined
    assert "+0.24 pp" in joined
    assert "Brent–WTI spread:" in joined
    assert "+4.30 USD/bbl" in joined

    # Prompt contains level-specific requirements and shared rules/schema.
    for level, phrase in (
        ("concise", "short cross-asset headline"),
        ("standard", "broader European, North American"),
        ("detailed", "fuller cross-asset picture"),
    ):
        prompt = prompts_market.build_market_prompt(
            interest={"name": "Markets"},
            run_date="2026-08-08",
            comprehensiveness=level,
            observations_block="OBS_BLOCK_MARKER",
            articles_block="ART_BLOCK_MARKER",
            unavailable_block="UNAVAIL_MARKER",
        )
        assert phrase in prompt
        for marker in ("OBS_BLOCK_MARKER", "ART_BLOCK_MARKER", "UNAVAIL_MARKER"):
            assert marker in prompt
        assert "headline_points" in prompt
        assert "key_moves" in prompt
        assert "article_ids" in prompt
        assert "never invent" in prompts_market.MARKET_SYSTEM.lower()
        assert "personalized trading instructions" in prompts_market.MARKET_SYSTEM
        assert level in prompt

    rapid_prompt = prompts_market.build_market_prompt(
        interest={"name": "Markets"},
        run_date="2026-08-08",
        comprehensiveness="standard",
        observations_block="", articles_block="", unavailable_block="",
        rapid_note="RAPID_MARKER",
    )
    assert "RAPID_MARKER" in rapid_prompt

    # Document section structure per level.
    payload = _valid_payload()
    articles = _sample_articles()
    selected_ids = [o.instrument_id for o in observations]
    unavailable = [{"instrument_id": "unknown_asset", "label": "Unknown", "reason": "unknown instrument"}]
    notes = ["Concise selection note."]
    common_kwargs = dict(
        payload=payload,
        raw=json.dumps(payload),
        observations=observations,
        unavailable=unavailable,
        articles=articles,
        selected_ids=selected_ids,
        notes=notes,
        interest_name="Markets",
        run_date="2026-08-08",
    )
    concise_doc = market_compose.market_document(
        **common_kwargs, comprehensiveness="concise"
    )
    standard_doc = market_compose.market_document(
        **common_kwargs, comprehensiveness="standard"
    )
    detailed_doc = market_compose.market_document(
        **common_kwargs, comprehensiveness="detailed"
    )

    concise_headings = {s.heading for s in concise_doc.sections}
    assert {"Cross-asset headline", "Key moves", "Market observations", "Status and caveats"} <= concise_headings
    assert "Unavailable or stale observations" in concise_headings
    assert "Current-run reporting" in concise_headings
    assert "Regional and sector movements" not in concise_headings

    standard_headings = {s.heading for s in standard_doc.sections}
    assert {
        "Regional and sector movements",
        "Economic releases and policy decisions",
        "Day ahead",
    } <= standard_headings
    assert "Cross-asset interactions" not in standard_headings

    detailed_headings = {s.heading for s in detailed_doc.sections}
    assert {
        "Cross-asset interactions",
        "Alternative explanations",
        "Watchlist",
    } <= detailed_headings
    assert "possibilities, not established facts" in _section_text(
        _section(detailed_doc, "Alternative explanations")
    )

    # Detailed observations include previous values and derived spreads.
    detailed_obs_text = _section_text(_section(detailed_doc, "Market observations"))
    assert "previous value 19000.00" in detailed_obs_text
    assert "10Y–2Y spread: +0.24 pp" in detailed_obs_text
    assert "Brent–WTI spread: +4.30 USD/bbl" in detailed_obs_text
    assert "market_observation" in {
        source.source_type
        for section in detailed_doc.sections
        for source in section.sources
    }
    assert "Fixture Source" in detailed_obs_text
    assert "https://fixture.test/source" in detailed_obs_text
    assert "Market observations are sourced and timestamped; delayed/stale labels indicate data freshness." in detailed_doc.notes
    assert "Concise selection note." in detailed_doc.notes

    # Missing model sections yield explicit no-sourced explanations.
    missing = copy.deepcopy(payload)
    for key in ("regional_movements", "economic_releases", "day_ahead"):
        missing.pop(key)
    missing_doc = market_compose.market_document(
        payload=missing,
        raw=json.dumps(missing),
        observations=[o for o in observations if not o.stale],
        unavailable=[],
        articles=articles,
        selected_ids=selected_ids,
        notes=[],
        interest_name="Markets",
        run_date="2026-08-08",
        comprehensiveness="standard",
    )
    for heading in (
        "Regional and sector movements",
        "Economic releases and policy decisions",
        "Day ahead",
    ):
        text = _section_text(_section(missing_doc, heading))
        assert text.startswith("No sourced")
        assert text.endswith("was available in the current run.")
    # No unavailable/stale and no notes -> short disclosure caveat.
    caveats_text = _section_text(_section(missing_doc, "Status and caveats"))
    assert "No unavailable or stale observations" in caveats_text

    # No article_ids -> no Current-run reporting section + explicit note.
    no_articles = copy.deepcopy(payload)
    no_articles["article_ids"] = []
    no_article_doc = market_compose.market_document(
        payload=no_articles,
        raw=json.dumps(no_articles),
        observations=observations,
        unavailable=[],
        articles=articles,
        selected_ids=selected_ids,
        notes=[],
        interest_name="Markets",
        run_date="2026-08-08",
        comprehensiveness="concise",
    )
    assert "Current-run reporting" not in {s.heading for s in no_article_doc.sections}
    assert "No current-run reporting sources were cited." in no_article_doc.notes


# ---- validation and fallback -----------------------------------------------


def test_numeric_validation_rejects_invented_figures_and_trading_instructions():
    observations = _sample_observations()
    articles = _sample_articles()
    selected_ids = [o.instrument_id for o in observations]
    payload = _valid_payload()
    assert market_compose.validate_market_payload(
        payload, observations, articles, selected_ids
    ) == []

    bad_number = copy.deepcopy(payload)
    bad_number["commentary"].append("Invented move of 99.9%.")
    errors = market_compose.validate_market_payload(
        bad_number, observations, articles, selected_ids
    )
    assert any("numeric" in e.lower() for e in errors)

    bad_percent = copy.deepcopy(payload)
    bad_percent["headline"] = "DAX jumps +42%"
    errors = market_compose.validate_market_payload(
        bad_percent, observations, articles, selected_ids
    )
    assert errors and any("numeric" in e.lower() for e in errors)

    bad_advice = copy.deepcopy(payload)
    bad_advice["commentary"] = ["You should buy DAX now."]
    errors = market_compose.validate_market_payload(
        bad_advice, observations, articles, selected_ids
    )
    assert any("trading instruction" in e.lower() for e in errors)

    for text in (
        "Buy the dip now.",
        "We recommend buying DAX.",
        "DAX price target is higher.",
        "We recommend that investors sell DAX.",
        "It is advisable to sell DAX here.",
        "A good entry point would be to buy the index.",
    ):
        candidate = copy.deepcopy(payload)
        candidate["commentary"] = [text]
        errors = market_compose.validate_market_payload(
            candidate, observations, articles, selected_ids
        )
        assert any("trading instruction" in e.lower() for e in errors), text

    for text in (
        "Short covering lifted equities.",
        "Short end yields rose.",
        "Short side flows dominated trading.",
        "Short term yields rose.",
        "Short dated paper trades higher.",
        "A short squeeze lifted equities.",
    ):
        candidate = copy.deepcopy(payload)
        candidate["commentary"] = [text]
        errors = market_compose.validate_market_payload(
            candidate, observations, articles, selected_ids
        )
        assert errors == [], (text, errors)

    bad_obs_id = copy.deepcopy(payload)
    bad_obs_id["key_moves"][0]["observation_ids"] = ["not_selected"]
    errors = market_compose.validate_market_payload(
        bad_obs_id, observations, articles, selected_ids
    )
    assert any("observation" in e.lower() for e in errors)

    bad_article_id = copy.deepcopy(payload)
    bad_article_id["article_ids"] = [99]
    errors = market_compose.validate_market_payload(
        bad_article_id, observations, articles, selected_ids
    )
    assert any("article" in e.lower() for e in errors)

    bad_type = copy.deepcopy(payload)
    bad_type["headline_points"] = "not a list"
    errors = market_compose.validate_market_payload(
        bad_type, observations, articles, selected_ids
    )
    assert errors

    bad_headline = copy.deepcopy(payload)
    bad_headline["headline"] = ""
    assert market_compose.validate_market_payload(
        bad_headline, observations, articles, selected_ids
    )
    assert not isinstance(payload, list)
    assert market_compose.validate_market_payload([], observations, articles, selected_ids)

    # formatted commas/percent compare numerically equal
    formatted = copy.deepcopy(payload)
    formatted["headline"] = "DAX at 19,242.10 points, up 1.27%"
    formatted["commentary"] = ["US 10Y yield +0.08 pp; EUR/USD 1.1025."]
    assert market_compose.validate_market_payload(
        formatted, observations, articles, selected_ids
    ) == []

    # Invalid model text never publishes; deterministic fallback with disclosed reason.
    unavailable = [{"instrument_id": "unknown_asset", "label": "Unknown", "reason": "unknown instrument"}]
    invalid_doc = market_compose.market_document(
        payload=bad_number,
        raw=json.dumps(bad_number),
        observations=observations,
        unavailable=unavailable,
        articles=articles,
        selected_ids=selected_ids,
        notes=[],
        interest_name="Markets",
        run_date="2026-08-08",
        comprehensiveness="standard",
    )
    assert invalid_doc.headline == "Market update — Markets · 2026-08-08"
    assert "Data-led market summary; model commentary was withheld" in invalid_doc.deck
    assert "99.9" not in invalid_doc.to_markdown()
    assert "99.9" not in invalid_doc.deck
    assert "withheld" in invalid_doc.deck.lower()
    markdown = invalid_doc.to_markdown()
    assert "19242.10" in markdown and "+242.10" in markdown
    assert "https://fixture.test/source" in markdown
    assert "Unavailable or stale observations" in markdown
    assert "unknown instrument" in markdown
    assert "No sourced model commentary" in markdown or "withheld" in markdown
    assert "Current-run reporting" not in {s.heading for s in invalid_doc.sections}
    assert all(
        source.source_type == "market_observation"
        for section in invalid_doc.sections
        for source in section.sources
    )

    advice_doc = market_compose.market_document(
        payload=bad_advice,
        raw=json.dumps(bad_advice),
        observations=observations,
        unavailable=[],
        articles=articles,
        selected_ids=selected_ids,
        notes=[],
        interest_name="Markets",
        run_date="2026-08-08",
        comprehensiveness="concise",
    )
    assert "You should buy" not in advice_doc.to_markdown()
    assert "buy DAX" not in advice_doc.to_markdown()

    direct = market_compose.fallback_document(
        observations=observations,
        unavailable=unavailable,
        notes=[],
        selected_ids=selected_ids,
        interest_name="Markets",
        run_date="2026-08-08",
        comprehensiveness="detailed",
        reason="validation failed for an unspecified reason",
        articles=articles,
    )
    assert direct.headline == "Market update — Markets · 2026-08-08"
    assert (
        direct.deck
        == "Data-led market summary; model commentary was withheld (validation failed for an unspecified reason)."
    )
    assert "10Y–2Y spread: +0.24 pp" in _section_text(_section(direct, "Market observations"))
    assert not any(
        source.source_type != "market_observation"
        for section in direct.sections
        for source in section.sources
    )


def test_market_validation_accepts_trading_noun_phrases():
    observations = _sample_observations()
    articles = _sample_articles()
    selected_ids = [o.instrument_id for o in observations]
    for text in (
        "We recommend that investors monitor short interest.",
        "We recommend the buy side remain cautious.",
        "It is advisable to monitor selling pressure.",
        "The entry point for buying bonds improved.",
    ):
        payload = _valid_payload()
        payload["commentary"] = [text]
        errors = market_compose.validate_market_payload(
            payload, observations, articles, selected_ids
        )
        assert errors == [], (text, errors)


# ---- pipeline stage and store ----------------------------------------------


def _pipeline(store, settings=None):
    return Pipeline(
        store=store,
        settings=settings or {"global": {"models": {"generation": "fixture-generation"}}},
        api_key="fixture-key",
    )


def _seed_run(store, *, name="Markets", articles=None):
    run_id = store.create_run(name)["id"]
    if articles is None:
        articles = [
            (
                "https://current.test/m1",
                "Current market article",
                "Fixture Wire",
                "CURRENT_MARKER content with 12 percent and 2026 data.",
            ),
        ]
    for url, title, feed, content in articles:
        store.insert_article(
            run_id=run_id,
            feed_name=feed,
            url=url,
            title=title,
            author=None,
            published_at="Sat, 08 Aug 2026 06:00:00 +0000",
            excerpt="Excerpt for " + title,
            content=content,
            content_status="full",
            source_meta=json.dumps({"content_type": "news_reporting", "status": "commercial"}),
        )
    return run_id


def test_pipeline_market_update_stores_one_row_and_discloses_unavailable_stale(
    store, fixture_server, monkeypatch
):
    port = fixture_server.server_port
    _point_market_endpoints(monkeypatch, port)
    run_id = _seed_run(store)
    # Prior-run and other-interest material must never reach the prompt.
    prior_run = _seed_run(
        store,
        name="Markets",
        articles=[("https://prior.test/p1", "Prior", "Wire", "PRIOR_RUN_MARKER")],
    )
    other_run = _seed_run(
        store,
        name="Germany",
        articles=[("https://other.test/o1", "Other", "Wire", "OTHER_INTEREST_MARKER")],
    )
    assert prior_run != other_run != run_id

    interest = {
        "name": "Markets",
        "enable_market_update": True,
        "market_comprehensiveness": "standard",
        "market_instruments": [
            "dax", "eur_usd", "us_10y", "brent", "gold", "unknown_asset",
        ],
    }
    llm = _FakeLLM(responses=[json.dumps(_fixture_market_payload())])
    pipeline = _pipeline(store)

    asyncio.run(pipeline._market(run_id, interest, llm))
    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert call["temperature"] == 0.3
    assert call["max_tokens"] == 32000
    assert call["model"] == "fixture-generation"
    assert store.get_run(run_id)["current_stage"] == "market"

    row, data, doc = _saved_market_document(store, run_id)
    assert row["word_count"] == doc.word_count() > 0
    markdown = doc.to_markdown()
    # Deterministic observation values/change/comparison/source/status labels.
    assert "19200.00" in markdown and "+200.00" in markdown and "+1.05%" in markdown
    assert "1.1580" in markdown and "-0.0020" in markdown
    assert "4.28" in markdown and "4.20" in markdown and "+0.08 pp" in markdown
    assert "https://stooq.com/q/?s=^dax" in markdown
    assert "https://fred.stlouisfed.org/series/DGS10" in markdown
    assert "Stooq" in markdown and "FRED" in markdown
    assert "end-of-day close (commercial data vendor, delayed)" in markdown
    assert "daily reference rate (not real-time)" in markdown
    assert "vs previous observation" in markdown
    assert "vs previous reference rate" in markdown
    assert "delayed" in markdown.lower()
    assert "observed 20" in markdown
    assert "Fixture market headline" in markdown
    assert "Unavailable or stale observations" in {s.heading for s in doc.sections}
    unavailable_text = _section_text(_section(doc, "Unavailable or stale observations"))
    assert "unknown_asset" in unavailable_text or "unknown instrument" in unavailable_text
    assert "Gold" in unavailable_text and "stale" in unavailable_text.lower()
    # No fabricated numbers from the model (fixture payload has no numeric claims).
    assert "99.9" not in markdown

    # Prompt carries current-run articles and observations only.
    prompt_text = "\n".join(m["content"] for m in call["messages"])
    assert "CURRENT_MARKER" in prompt_text
    assert "https://current.test/m1" in prompt_text
    assert "PRIOR_RUN_MARKER" not in prompt_text
    assert "https://prior.test/p1" not in prompt_text
    assert "OTHER_INTEREST_MARKER" not in prompt_text
    assert "https://other.test/o1" not in prompt_text
    assert "19200.00" in prompt_text and "+200.00" in prompt_text
    assert "https://fred.stlouisfed.org/series/DGS10" in prompt_text
    assert "unknown_asset" in prompt_text
    assert "delay_label:" in prompt_text and "market_status:" in prompt_text
    assert "headline_points" in prompt_text and "key_moves" in prompt_text
    assert "Fixture market headline" not in prompt_text

    # Second call: idempotent, no new LLM call, still one row.
    calls_before = len(llm.calls)
    asyncio.run(pipeline._market(run_id, interest, llm))
    assert len(llm.calls) == calls_before
    rows = store._execute("SELECT count(*) FROM market_updates WHERE run_id = ?", (run_id,)).fetchone()[0]
    assert rows == 1


def _fixture_market_payload():
    return {
        "headline": "Fixture market headline",
        "deck": "Fixture market deck.",
        "headline_points": ["Fixture cross-asset point."],
        "key_moves": [],
        "commentary": ["Fixture market commentary without numeric claims."],
        "regional_movements": ["Fixture regional movement."],
        "economic_releases": ["Fixture release summary."],
        "day_ahead": ["Fixture day-ahead item."],
        "cross_asset_interactions": ["Fixture interaction."],
        "alternative_explanations": ["Fixture alternative explanation."],
        "watchlist": ["Fixture watchlist item."],
        "caveats": ["Fixture caveat."],
        "article_ids": [1],
    }


def test_market_update_disabled_produces_nothing(store):
    run_id = store.create_run("Markets")["id"]
    llm = _FakeLLM()
    pipeline = _pipeline(store)
    asyncio.run(pipeline._market(run_id, {"name": "Markets"}, llm))
    assert llm.calls == []
    assert store.get_market_update_for_run(run_id) is None
    assert store.get_run(run_id)["current_stage"] is None

    asyncio.run(
        pipeline._market(
            run_id, {"name": "Markets", "enable_market_update": False}, llm
        )
    )
    assert llm.calls == []
    assert store.get_market_update_for_run(run_id) is None


def test_market_evidence_uses_current_run_articles_only(
    store, fixture_server, monkeypatch
):
    port = fixture_server.server_port
    _point_market_endpoints(monkeypatch, port)
    run_id = _seed_run(
        store,
        articles=[
            (
                "https://current.test/a1",
                "Current evidence title",
                "Fixture Wire",
                "CURRENT_MARKER " + ("x" * 1300) + " TAIL_MARKER",
            ),
            (
                "https://current.test/a2",
                "Second evidence title",
                "Fixture Wire",
                "SECOND_MARKER content.",
            ),
        ],
    )
    prior_run = store.create_run("Markets")["id"]
    store.insert_article(
        run_id=prior_run, feed_name="Wire", url="https://prior.test/p1",
        title="Prior", author=None,
        published_at="Sat, 08 Aug 2026 06:00:00 +0000",
        excerpt="Prior", content="PRIOR_RUN_MARKER", content_status="full",
    )
    other_run = store.create_run("Geopolitics")["id"]
    store.insert_article(
        run_id=other_run, feed_name="Wire", url="https://other.test/o1",
        title="Other", author=None,
        published_at="Sat, 08 Aug 2026 06:00:00 +0000",
        excerpt="Other", content="OTHER_INTEREST_MARKER", content_status="full",
    )

    interest = {
        "name": "Markets",
        "enable_market_update": True,
        "market_comprehensiveness": "standard",
        "market_instruments": ["dax", "eur_usd"],
    }
    llm = _FakeLLM(responses=[json.dumps(_fixture_market_payload())])
    asyncio.run(_pipeline(store)._market(run_id, interest, llm))
    prompt_text = "\n".join(m["content"] for m in llm.calls[0]["messages"])
    assert "CURRENT_MARKER" in prompt_text
    assert "https://current.test/a1" in prompt_text
    assert "https://current.test/a2" in prompt_text
    assert "TAIL_MARKER" not in prompt_text  # truncated to 1200 chars
    assert "PRIOR_RUN_MARKER" not in prompt_text
    assert "https://prior.test/p1" not in prompt_text
    assert "OTHER_INTEREST_MARKER" not in prompt_text
    assert "https://other.test/o1" not in prompt_text
    assert "[1]" in prompt_text and "[2]" in prompt_text
    assert "news_reporting" in prompt_text

    _, _, doc = _saved_market_document(store, run_id)
    reporting = _section(doc, "Current-run reporting")
    assert reporting.sources
    assert reporting.sources[0].url == "https://current.test/a1"
    assert reporting.sources[0].publisher == "Fixture Wire"

    # Unknown article ids never pass validation, even if they point at a
    # prior run's article position.
    payload = _fixture_market_payload()
    payload["article_ids"] = [3]
    assert market_compose.validate_market_payload(
        payload,
        [o for o in _sample_observations() if o.instrument_id in {"dax", "eur_usd"}],
        store.get_articles_for_run(run_id),
        ["dax", "eur_usd"],
    )


def test_provider_outage_and_llm_failure_still_produce_disclosed_data_led_update(
    store, fixture_server, monkeypatch, tmp_path
):
    port = fixture_server.server_port
    _point_market_endpoints(monkeypatch, port)
    monkeypatch.setattr(
        market, "ECB_HIST_URL", f"http://127.0.0.1:{port}/market/missing/ecb.xml"
    )
    monkeypatch.setattr(
        market,
        "FRED_CSV_URL_TEMPLATE",
        f"http://127.0.0.1:{port}/market/missing/{{series}}.csv",
    )
    monkeypatch.setattr(
        market,
        "STOOQ_CSV_URL_TEMPLATE",
        f"http://127.0.0.1:{port}/market/missing/{{symbol}}.csv",
    )
    run_id = store.create_run("Markets")["id"]
    interest = {
        "name": "Markets",
        "enable_market_update": True,
        "market_comprehensiveness": "standard",
        "market_instruments": ["dax", "eur_usd", "us_10y"],
    }
    outage_llm = _FakeLLM(error=RuntimeError("model down"))
    asyncio.run(_pipeline(store)._market(run_id, interest, outage_llm))
    _, _, outage_doc = _saved_market_document(store, run_id)
    outage_text = outage_doc.to_markdown()
    assert "Unavailable or stale observations" in {s.heading for s in outage_doc.sections}
    assert "dax" in outage_text and "eur_usd" in outage_text and "us_10y" in outage_text
    assert "withheld" in outage_doc.deck.lower()
    assert "19200.00" not in outage_text
    assert "No sourced model commentary" in outage_text or "withheld" in outage_text

    # Healthy providers + LLM failure -> fallback still carries observations.
    _point_market_endpoints(monkeypatch, port)
    llm_run = store.create_run("Markets")["id"]
    llm_interest = dict(interest)
    llm_llm = _FakeLLM(error=RuntimeError("fixture 99.9% crash"))
    asyncio.run(_pipeline(store)._market(llm_run, llm_interest, llm_llm))
    _, _, fallback_doc = _saved_market_document(store, llm_run)
    fallback_text = fallback_doc.to_markdown()
    assert "19200.00" in fallback_text and "+200.00" in fallback_text
    assert "https://stooq.com/q/?s=^dax" in fallback_text
    assert "withheld" in fallback_doc.deck.lower()
    assert "99.9" not in fallback_text and "99.9" not in fallback_doc.deck
    assert "No sourced model commentary" in fallback_text or (
        "no sourced commentary" in fallback_text.lower()
    )
    assert "Unavailable or stale observations" in fallback_text or "stale" in fallback_text.lower()

    # Full pipeline run with market enabled and a non-JSON fixture response
    # still completes; the fallback is stored when the real market POST mock
    # is not present yet (Task 6 adds it).
    full_run_id = asyncio.run(
        _pipeline(
            store,
            settings=make_settings(port, tmp_path / "out"),
        ).run(
            make_interest(
                port,
                ["file"],
                name="Markets",
                enable_market_update=True,
                market_comprehensiveness="concise",
                market_instruments=["dax", "eur_usd"],
                enable_summary=False,
                enable_script=False,
                enable_script_de=False,
                enable_brief=False,
            )
        )
    )
    assert store.get_run(full_run_id)["status"] == "completed"
    _, _, run_doc = _saved_market_document(store, full_run_id)
    assert "19200.00" in run_doc.to_markdown()


def test_pipeline_run_order_includes_market_before_brief(store):
    class RecordingPipeline(Pipeline):
        def __init__(self):
            super().__init__(store=store, settings={"global": {}}, api_key="fixture-key")
            self.stages = []

        async def _scrape(self, run_id, interest):
            self.stages.append("scrape")

        async def _analyze(self, run_id, interest, llm):
            self.stages.append("analyze")

        async def _generate(self, run_id, interest, llm):
            self.stages.append("generate")

        async def _intelligence(self, run_id, interest, llm):
            self.stages.append("intelligence")

        async def _market(self, run_id, interest, llm):
            self.stages.append("market")

        async def _brief(self, run_id, interest, llm):
            self.stages.append("brief")

    pipeline = RecordingPipeline()
    run_id = asyncio.run(pipeline.run({"name": "Markets"}))
    assert pipeline.stages == [
        "scrape", "analyze", "generate", "intelligence", "market", "brief",
    ]
    assert store.get_run(run_id)["status"] == "completed"


def test_market_update_store_methods_are_idempotent(store):
    run_id = store.create_run("Markets")["id"]
    assert store.get_market_update_for_run(run_id) is None
    assert store.insert_market_update(run_id=run_id, content='{"x": 1}', word_count=3) is True
    assert store.insert_market_update(run_id=run_id, content='{"x": 2}', word_count=9) is False
    row = store.get_market_update_for_run(run_id)
    assert row is not None
    assert row["run_id"] == run_id
    assert row["content"] == '{"x": 1}'
    assert row["word_count"] == 3
