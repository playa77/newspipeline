"""End-to-end Phase 1 acceptance: delivery of intelligence and market outputs.

Hermetic: fixture HTTP server (feed, articles, market providers, mock LLM),
fake SMTP server, isolated Store and tmp output directories.
"""

# version: 0.1.0

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from email import message_from_string
from email.header import decode_header, make_header

from newspipeline import compose, delivery, market
from newspipeline.delivery import deliver_run
from newspipeline.pipeline import Pipeline
from newspipeline.store import Store

from conftest import make_interest, make_settings


def _run_pipeline(store, settings, interest, api_key="e2e-key"):
    pipeline = Pipeline(store=store, settings=settings, api_key=api_key)
    return asyncio.run(pipeline.run(interest))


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


def _settings_with_smtp(http_port, smtp_port, output_dir):
    return make_settings(
        http_port,
        output_dir,
        smtp={"host": "127.0.0.1", "port": smtp_port},
        user={"email": "fallback@example.com"},
    )


def _markets_interest(http_port, **overrides):
    interest = make_interest(
        http_port,
        ["file", "email"],
        name="Markets",
        enable_summary=True,
        enable_script=True,
        enable_script_de=False,
        enable_brief=True,
        enable_intelligence_analysis=True,
        intelligence_rapid_check=False,
        enable_market_update=True,
        market_comprehensiveness="standard",
        market_instruments=["dax", "eur_usd", "sp500", "us_10y", "brent"],
        email_themes=True,
        editorial_scope="markets",
    )
    interest.update(overrides)
    return interest


def _parse_email(raw):
    msg = message_from_string(raw)
    subject = str(make_header(decode_header(msg["Subject"])))
    assert msg.is_multipart() and msg.get_content_type() == "multipart/alternative"
    parts = list(msg.walk())
    plain = next(p for p in parts if p.get_content_type() == "text/plain")
    html = next(p for p in parts if p.get_content_type() == "text/html")
    return (
        subject,
        plain.get_payload(decode=True).decode(),
        html.get_payload(decode=True).decode(),
    )


def _parse_all(emails):
    return [_parse_email(e["data"]) for e in emails]


def _flat(text):
    return " ".join(text.split())


def _assert_both(plain, html, needle):
    assert needle in _flat(plain), f"missing {needle!r} in plain text"
    assert needle in _flat(html), f"missing {needle!r} in HTML"


def _assert_both_ci(plain, html, needle):
    lowered = needle.lower()
    assert lowered in _flat(plain).lower(), f"missing {needle!r} in plain text"
    assert lowered in _flat(html).lower(), f"missing {needle!r} in HTML"


def _fixture_observation_dates():
    today = datetime.now(UTC).date()
    latest = today - timedelta(days=1)
    previous = latest - timedelta(days=1)
    return previous.isoformat(), latest.isoformat(), today.isoformat()


def _request_text(request):
    return "\n".join(
        str(message.get("content", ""))
        for message in request["body"]["messages"]
    )


def _run_blob(store, run_id):
    parts = []
    for theme in store.get_themes_for_run(run_id):
        parts.append(theme.get("title") or "")
        parts.append(theme.get("description") or "")
        parts.extend(
            row.get("content") or ""
            for row in store.get_deliverables_for_theme(theme["id"])
        )
    brief = store.get_brief_for_run(run_id)
    if brief:
        parts.append(brief.get("content") or "")
    market_row = store.get_market_update_for_run(run_id)
    if market_row:
        parts.append(market_row.get("content") or "")
    return "\n".join(parts)


def test_markets_interest_delivers_separate_market_update_and_theme_intelligence_analysis(
    isolated_config, fixture_server, smtp_server, store, tmp_path, monkeypatch,
):
    _point_market_endpoints(monkeypatch, fixture_server.server_port)
    settings = _settings_with_smtp(
        fixture_server.server_port,
        smtp_server.server_address[1],
        tmp_path / "output",
    )
    interest = _markets_interest(fixture_server.server_port)

    run_id = _run_pipeline(store, settings, interest)
    assert store.get_run(run_id)["status"] == "completed"

    themes = store.get_themes_for_run(run_id)
    assert len(themes) == 2
    for theme in themes:
        rows = store.get_deliverables_for_theme(theme["id"])
        kinds = [row["deliverable_type"] for row in rows]
        assert kinds.count("intelligence_analysis") == 1, kinds
        assert set(kinds) == {"summary", "script", "intelligence_analysis"}
        analysis = store.get_deliverable(theme["id"], "intelligence_analysis")
        assert "Fixture key judgment one." in analysis["content"]

    market_row = store.get_market_update_for_run(run_id)
    assert market_row is not None
    assert "Fixture market headline" in market_row["content"]
    market_count = store._execute(
        "SELECT COUNT(*) FROM market_updates WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    assert market_count == 1

    result = deliver_run(
        run_id=run_id, store=store, settings=settings, interest=interest
    )
    assert result["emails_sent"] == 4
    emails = smtp_server.captured_emails
    assert len(emails) == 4
    parsed = _parse_all(emails)
    subjects = [item[0] for item in parsed]
    assert sum("Daily Brief" in subject for subject in subjects) == 1, subjects
    assert sum("Theme:" in subject for subject in subjects) == 2, subjects
    assert sum("Market Update" in subject for subject in subjects) == 1, subjects

    brief = next(item for item in parsed if "Daily Brief" in item[0])
    theme_emails = [item for item in parsed if "Theme:" in item[0]]
    market_email = next(item for item in parsed if "Market Update" in item[0])

    # Brief: synthesized from theme titles/descriptions only; never a container
    # for analyses or market content.
    _assert_both(brief[1], brief[2], "Fixture brief headline")
    _assert_both_ci(brief[1], brief[2], "Fixture topic 1")
    _assert_both_ci(brief[1], brief[2], "Fixture topic 2")
    port = fixture_server.server_port
    _assert_both(brief[1], brief[2], f"http://127.0.0.1:{port}/a1")
    _assert_both(brief[1], brief[2], f"http://127.0.0.1:{port}/a2")
    for forbidden in (
        "intelligence analysis",
        "competing hypotheses",
        "market observations",
        "fixture market headline",
    ):
        assert forbidden not in _flat(brief[1]).lower(), forbidden
        assert forbidden not in _flat(brief[2]).lower(), forbidden

    # Theme emails carry the stored analysis and their own sources.
    assert len(theme_emails) == 2
    expected_sources = {
        "Renewable Energy Surge": ["/a1", "/a2"],
        "Grid Storage Policy": ["/a1"],
    }
    forbidden_sources = {"Grid Storage Policy": ["/a2"]}
    for email in theme_emails:
        plain, html = email[1], email[2]
        _assert_both_ci(plain, html, "Intelligence Analysis")
        _assert_both_ci(plain, html, "Competing hypotheses")
        _assert_both_ci(plain, html, "Confidence and caveats")
        _assert_both(plain, html, "Fixture key judgment one.")
        assert "Fixture market headline" not in _flat(plain)
        assert "Fixture market headline" not in _flat(html)
        assert "market observations" not in _flat(plain).lower()
        assert "market observations" not in _flat(html).lower()
        title = next(t for t in expected_sources if t in email[0])
        for suffix in expected_sources[title]:
            url = f"http://127.0.0.1:{port}{suffix}"
            _assert_both(plain, html, url)
        for suffix in forbidden_sources.get(title, []):
            url = f"http://127.0.0.1:{port}{suffix}"
            assert url not in plain and url not in html

    # Market update email is a separate interest-level output.
    mplain, mhtml = market_email[1], market_email[2]
    _assert_both_ci(mplain, mhtml, "Market observations")
    _assert_both(mplain, mhtml, "Fixture market headline")
    _assert_both(mplain, mhtml, "Fixture market deck.")
    _assert_both(mplain, mhtml, "19200.00")
    _assert_both(mplain, mhtml, "+200.00")
    _assert_both(mplain, mhtml, "+1.05%")
    _assert_both(mplain, mhtml, "https://stooq.com/q/?s=^dax")
    previous, latest, today = _fixture_observation_dates()
    _assert_both(mplain, mhtml, f"observed {latest}")
    _assert_both(
        mplain, mhtml, f"comparison vs previous observation ({previous})"
    )
    _assert_both(mplain, mhtml, f"delay: delayed — 1 day old relative to {today}")
    for forbidden in ("Fixture summary headline", "Fixture brief headline"):
        assert forbidden not in _flat(mplain)
        assert forbidden not in _flat(mhtml)
    assert "competing hypotheses" not in _flat(mplain).lower()
    assert "competing hypotheses" not in _flat(mhtml).lower()

    # Archive: brief, two theme reports, and a separate market-update.md.
    files = {path.name: path for path in result["files"]}
    assert set(files) == {
        "brief.md",
        "theme-01-renewable-energy-surge.md",
        "theme-02-grid-storage-policy.md",
        "market-update.md",
    }
    for name in ("theme-01-renewable-energy-surge.md", "theme-02-grid-storage-policy.md"):
        theme_md = files[name].read_text()
        assert "## Intelligence Analysis" in theme_md
        assert "## Competing hypotheses" in theme_md
        assert "## Confidence and caveats" in theme_md
        assert "Fixture key judgment one." in theme_md
        assert "Fixture market headline" not in theme_md

    brief_md = files["brief.md"].read_text()
    assert "# Fixture brief headline" in brief_md
    for forbidden in (
        "Intelligence Analysis",
        "Competing hypotheses",
        "Market observations",
        "Fixture market headline",
    ):
        assert forbidden not in brief_md

    market_md = files["market-update.md"].read_text()
    assert "## Market observations" in market_md
    assert "19200.00" in market_md and "+200.00" in market_md
    assert "https://stooq.com/q/?s=^dax" in market_md
    assert "market status: end-of-day close (commercial data vendor, delayed)" in market_md
    assert f"observed {latest}" in market_md
    assert f"vs previous observation ({previous})" in market_md
    assert f"delay: delayed — 1 day old relative to {today}" in market_md
    assert "Fixture brief headline" not in market_md
    assert "Fixture summary headline" not in market_md


def test_suppressed_theme_emails_still_archive_analysis_and_send_only_market_and_brief(
    isolated_config, fixture_server, smtp_server, store, tmp_path, monkeypatch,
):
    _point_market_endpoints(monkeypatch, fixture_server.server_port)
    settings = _settings_with_smtp(
        fixture_server.server_port,
        smtp_server.server_address[1],
        tmp_path / "output",
    )
    interest = _markets_interest(
        fixture_server.server_port, email_themes=False
    )

    run_id = _run_pipeline(store, settings, interest)
    assert store.get_run(run_id)["status"] == "completed"
    themes = store.get_themes_for_run(run_id)
    for theme in themes:
        assert store.get_deliverable(theme["id"], "intelligence_analysis") is not None
        assert store.get_deliverable(theme["id"], "summary") is not None

    result = deliver_run(
        run_id=run_id, store=store, settings=settings, interest=interest
    )
    assert result["emails_sent"] == 2
    assert len(smtp_server.captured_emails) == 2
    parsed = _parse_all(smtp_server.captured_emails)
    subjects = [item[0] for item in parsed]
    assert sum("Daily Brief" in subject for subject in subjects) == 1, subjects
    assert sum("Market Update" in subject for subject in subjects) == 1, subjects
    assert not any("Theme:" in subject for subject in subjects), subjects

    brief = next(item for item in parsed if "Daily Brief" in item[0])
    assert "Fixture brief headline" in _flat(brief[1])
    for forbidden in (
        "intelligence analysis",
        "competing hypotheses",
        "market observations",
        "fixture market headline",
    ):
        assert forbidden not in _flat(brief[1]).lower()
        assert forbidden not in _flat(brief[2]).lower()

    market_email = next(item for item in parsed if "Market Update" in item[0])
    assert "Fixture market headline" in _flat(market_email[1])
    _assert_both_ci(market_email[1], market_email[2], "Market observations")

    files = {path.name: path for path in result["files"]}
    assert set(files) == {
        "brief.md",
        "theme-01-renewable-energy-surge.md",
        "theme-02-grid-storage-policy.md",
        "market-update.md",
    }
    for name in ("theme-01-renewable-energy-surge.md", "theme-02-grid-storage-policy.md"):
        theme_md = files[name].read_text()
        assert "## Intelligence Analysis" in theme_md
        assert "## Competing hypotheses" in theme_md
        assert "Fixture key judgment one." in theme_md
    brief_md = files["brief.md"].read_text()
    assert "# Fixture brief headline" in brief_md
    for forbidden in (
        "Intelligence Analysis",
        "Competing hypotheses",
        "Market observations",
        "Fixture market headline",
    ):
        assert forbidden not in brief_md


def test_market_update_is_not_merged_and_brief_content_stable(
    isolated_config, fixture_server, smtp_server, store, tmp_path, monkeypatch,
):
    _point_market_endpoints(monkeypatch, fixture_server.server_port)
    port = fixture_server.server_port
    smtp_port = smtp_server.server_address[1]
    settings_with = _settings_with_smtp(port, smtp_port, tmp_path / "with")
    settings_without = _settings_with_smtp(port, smtp_port, tmp_path / "without")
    interest_with = _markets_interest(port)
    interest_without = _markets_interest(port, enable_market_update=False)

    run_with = _run_pipeline(store, settings_with, interest_with)
    assert store.get_run(run_with)["status"] == "completed"
    assert store.get_market_update_for_run(run_with) is not None
    result_with = deliver_run(
        run_id=run_with, store=store, settings=settings_with, interest=interest_with
    )
    assert result_with["emails_sent"] == 4
    parsed_with = _parse_all(smtp_server.captured_emails)
    brief_email_with = next(item for item in parsed_with if "Daily Brief" in item[0])
    brief_md_with = next(
        path for path in result_with["files"] if path.name == "brief.md"
    ).read_text()
    brief_content_with = store.get_brief_for_run(run_with)["content"]

    store_without = Store(tmp_path / "without.db")
    try:
        run_without = _run_pipeline(store_without, settings_without, interest_without)
        assert store_without.get_run(run_without)["status"] == "completed"
        assert store_without.get_market_update_for_run(run_without) is None
        result_without = deliver_run(
            run_id=run_without,
            store=store_without,
            settings=settings_without,
            interest=interest_without,
        )
        assert result_without["emails_sent"] == 3
        assert len(smtp_server.captured_emails) == 7
        parsed_without = _parse_all(smtp_server.captured_emails[4:])
        subjects_without = [item[0] for item in parsed_without]
        assert sum("Market Update" in s for s in subjects_without) == 0
        assert sum("Daily Brief" in s for s in subjects_without) == 1
        brief_email_without = next(
            item for item in parsed_without if "Daily Brief" in item[0]
        )
        brief_md_without = next(
            path for path in result_without["files"] if path.name == "brief.md"
        ).read_text()
        assert brief_content_with == store_without.get_brief_for_run(run_without)["content"]
        assert brief_md_with == brief_md_without
        assert brief_email_with[1] == brief_email_without[1]
        assert brief_email_with[2] == brief_email_without[2]
    finally:
        store_without.close()

    for text in (brief_md_with, brief_md_without):
        for forbidden in (
            "Intelligence Analysis",
            "Competing hypotheses",
            "Market observations",
            "Fixture market headline",
        ):
            assert forbidden not in text
    for plain, html in (
        (brief_email_with[1], brief_email_with[2]),
        (brief_email_without[1], brief_email_without[2]),
    ):
        for forbidden in (
            "intelligence analysis",
            "competing hypotheses",
            "market observations",
            "fixture market headline",
        ):
            assert forbidden not in _flat(plain).lower()
            assert forbidden not in _flat(html).lower()


def test_analysis_is_not_regenerated_on_redelivery_or_render(
    isolated_config, fixture_server, smtp_server, store, tmp_path, monkeypatch,
):
    _point_market_endpoints(monkeypatch, fixture_server.server_port)
    settings = _settings_with_smtp(
        fixture_server.server_port,
        smtp_server.server_address[1],
        tmp_path / "output",
    )
    interest = _markets_interest(fixture_server.server_port)

    run_id = _run_pipeline(store, settings, interest)
    assert store.get_run(run_id)["status"] == "completed"
    llm_requests = len(fixture_server.captured_llm_requests)
    themes = store.get_themes_for_run(run_id)
    analysis_before = {
        theme["id"]: store.get_deliverable(
            theme["id"], "intelligence_analysis"
        )["content"]
        for theme in themes
    }
    market_before = store.get_market_update_for_run(run_id)["content"]
    brief_before = store.get_brief_for_run(run_id)["content"]

    result1 = deliver_run(
        run_id=run_id, store=store, settings=settings, interest=interest
    )
    assert result1["emails_sent"] == 4
    files1 = {path.name: path.read_text() for path in result1["files"]}
    assert len(fixture_server.captured_llm_requests) == llm_requests

    result2 = deliver_run(
        run_id=run_id, store=store, settings=settings, interest=interest
    )
    assert result2["emails_sent"] == 4
    files2 = {path.name: path.read_text() for path in result2["files"]}
    assert files2 == files1
    assert len(smtp_server.captured_emails) == 8
    assert len(fixture_server.captured_llm_requests) == llm_requests

    for theme in themes:
        rows = [
            row
            for row in store.get_deliverables_for_theme(theme["id"])
            if row["deliverable_type"] == "intelligence_analysis"
        ]
        assert len(rows) == 1
        assert rows[0]["content"] == analysis_before[theme["id"]]
        document = compose.load_document(
            rows[0]["content"], interest_name="Markets"
        )
        headings = [section.heading for section in document.sections]
        assert "Competing hypotheses" in headings
        assert "Confidence and caveats" in headings
        assert "Sources" in headings

    assert store.get_market_update_for_run(run_id)["content"] == market_before
    market_count = store._execute(
        "SELECT COUNT(*) FROM market_updates WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    assert market_count == 1
    assert store.get_brief_for_run(run_id)["content"] == brief_before

    parsed = _parse_all(smtp_server.captured_emails)
    assert sum("Daily Brief" in item[0] for item in parsed) == 2
    assert sum("Theme:" in item[0] for item in parsed) == 4
    assert sum("Market Update" in item[0] for item in parsed) == 2
    for subject, plain, html in parsed:
        if "Theme:" in subject:
            assert "Fixture key judgment one." in _flat(plain)
            assert "Fixture key judgment one." in _flat(html)


def test_scheduled_delivery_snapshot_retains_new_outputs(
    isolated_config, fixture_server, smtp_server, store, tmp_path, monkeypatch,
):
    _point_market_endpoints(monkeypatch, fixture_server.server_port)
    settings = _settings_with_smtp(
        fixture_server.server_port,
        smtp_server.server_address[1],
        tmp_path / "output",
    )
    settings["global"]["api_key"] = "must-not-be-saved"
    interest = _markets_interest(
        fixture_server.server_port,
        editorial_scope="markets",
        intelligence_rapid_check=True,
        delivery_schedule={"start_time": "09:00", "timezone": "UTC"},
    )

    run_id = _run_pipeline(store, settings, interest)
    assert store.get_run(run_id)["status"] == "completed"
    assert len(smtp_server.captured_emails) == 0

    status, dispatched = delivery.dispatch_finished_run(
        run_id=run_id, store=store, settings=settings, interest=interest
    )
    assert status == "completed"
    assert dispatched["delivery_status"] == "pending"
    assert len(smtp_server.captured_emails) == 0

    raw_payload = store._execute(
        "SELECT payload FROM pending_deliveries WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    payload = json.loads(raw_payload)
    snapshot = payload["interest"]
    expected = {
        "enable_market_update": True,
        "market_comprehensiveness": "standard",
        "market_instruments": ["dax", "eur_usd", "sp500", "us_10y", "brent"],
        "enable_intelligence_analysis": True,
        "intelligence_rapid_check": True,
        "editorial_scope": "markets",
        "delivery": ["file", "email"],
        "email_themes": True,
        "enable_summary": True,
        "enable_script": True,
        "enable_script_de": False,
        "enable_brief": True,
    }
    for key, value in expected.items():
        assert snapshot.get(key) == value, (key, snapshot.get(key))
    assert snapshot.get("email_recipient") == "fallback@example.com"
    assert "must-not-be-saved" not in raw_payload
    assert "api_key" not in snapshot
    assert "api_key" not in payload.get("settings", {}).get("global", {})

    jobs = store.list_deliveries("")
    assert len(jobs) == 1 and jobs[0]["status"] == "pending"
    due = datetime.fromisoformat(jobs[0]["due_at"])
    assert delivery.deliver_due(store, due - timedelta(seconds=1)) == 0
    assert len(smtp_server.captured_emails) == 0
    assert delivery.deliver_due(store, due) == 1
    assert store.list_deliveries("")[0]["status"] == "completed"

    parsed = _parse_all(smtp_server.captured_emails)
    assert len(parsed) == 4
    subjects = [item[0] for item in parsed]
    assert sum("Daily Brief" in subject for subject in subjects) == 1
    assert sum("Theme:" in subject for subject in subjects) == 2
    assert sum("Market Update" in subject for subject in subjects) == 1
    brief = next(item for item in parsed if "Daily Brief" in item[0])
    for forbidden in (
        "intelligence analysis",
        "competing hypotheses",
        "market observations",
        "fixture market headline",
    ):
        assert forbidden not in _flat(brief[1]).lower()
        assert forbidden not in _flat(brief[2]).lower()
    for subject, plain, html in parsed:
        if "Theme:" in subject:
            _assert_both_ci(plain, html, "Competing hypotheses")
            _assert_both(plain, html, "Fixture key judgment one.")
        if "Market Update" in subject:
            _assert_both_ci(plain, html, "Market observations")
            _assert_both(plain, html, "Fixture market headline")
            assert "Fixture brief headline" not in _flat(plain)

    output_files = list((tmp_path / "output").rglob("*.md"))
    names = {path.name for path in output_files}
    assert {
        "brief.md",
        "theme-01-renewable-energy-surge.md",
        "theme-02-grid-storage-policy.md",
        "market-update.md",
    } <= names
    for path in output_files:
        if path.name.startswith("theme-"):
            text = path.read_text()
            assert "## Intelligence Analysis" in text
            assert "Fixture key judgment one." in text
        if path.name == "market-update.md":
            text = path.read_text()
            assert "## Market observations" in text
            assert "Fixture market headline" in text
            assert "Fixture brief headline" not in text


def test_two_interests_stay_isolated_for_new_outputs(
    isolated_config, fixture_server, smtp_server, store, tmp_path, monkeypatch,
):
    _point_market_endpoints(monkeypatch, fixture_server.server_port)
    port = fixture_server.server_port
    settings = make_settings(port, tmp_path / "output")
    geo_feed = {
        "name": "Geopolitics Wire",
        "url": f"http://127.0.0.1:{port}/feed-geopolitics.xml",
        "category": "news",
    }
    de_feed = {
        "name": "Germany Wire",
        "url": f"http://127.0.0.1:{port}/feed-germany.xml",
        "category": "news",
    }
    geo_interest = make_interest(
        port,
        ["file"],
        name="Geopolitics",
        feeds=[geo_feed],
        editorial_scope="geopolitics",
        enable_intelligence_analysis=True,
        intelligence_rapid_check=False,
        enable_market_update=True,
        market_comprehensiveness="standard",
        market_instruments=["dax", "eur_usd"],
        enable_script_de=False,
    )
    de_interest = make_interest(
        port,
        ["file"],
        name="Germany",
        feeds=[de_feed],
        editorial_scope="germany",
        enable_intelligence_analysis=True,
        intelligence_rapid_check=False,
        enable_market_update=False,
        enable_script_de=False,
    )

    start = len(fixture_server.captured_llm_requests)
    geo_run = _run_pipeline(store, settings, geo_interest)
    assert store.get_run(geo_run)["status"] == "completed"
    geo_requests = fixture_server.captured_llm_requests[start:]

    mid = len(fixture_server.captured_llm_requests)
    de_run = _run_pipeline(store, settings, de_interest)
    assert store.get_run(de_run)["status"] == "completed"
    de_requests = fixture_server.captured_llm_requests[mid:]
    assert geo_requests and de_requests

    geo_articles = store.get_articles_for_run(geo_run)
    de_articles = store.get_articles_for_run(de_run)
    assert len(geo_articles) == 2 and len(de_articles) == 2
    assert all(article["feed_name"] == "Geopolitics Wire" for article in geo_articles)
    assert all(article["feed_name"] == "Germany Wire" for article in de_articles)
    assert {article["url"].rsplit("/", 1)[-1] for article in geo_articles} == {
        "geo-a1", "geo-a2",
    }
    assert {article["url"].rsplit("/", 1)[-1] for article in de_articles} == {
        "de-a1", "de-a2",
    }
    assert all("GEOPOLITICS_MARKER" in article["content"] for article in geo_articles)
    assert all("GERMANY_MARKER" in article["content"] for article in de_articles)

    geo_blob = _run_blob(store, geo_run)
    de_blob = _run_blob(store, de_run)
    assert "/geo-a" in geo_blob and "Geopolitics Wire" in geo_blob
    assert "/de-a" not in geo_blob
    assert "Germany Wire" not in geo_blob
    assert "Germany Fixture" not in geo_blob
    assert "GERMANY_MARKER" not in geo_blob
    assert "/de-a" in de_blob and "Germany Wire" in de_blob
    assert "/geo-a" not in de_blob
    assert "Geopolitics Wire" not in de_blob
    assert "Geo Fixture" not in de_blob
    assert "GEOPOLITICS_MARKER" not in de_blob

    assert store.get_market_update_for_run(geo_run) is not None
    assert "Geo Fixture One" in store.get_market_update_for_run(geo_run)["content"]
    assert "/geo-a1" in store.get_market_update_for_run(geo_run)["content"]
    assert store.get_market_update_for_run(de_run) is None

    for run_id in (geo_run, de_run):
        themes = store.get_themes_for_run(run_id)
        assert len(themes) == 2
        for theme in themes:
            rows = store.get_deliverables_for_theme(theme["id"])
            assert sum(
                row["deliverable_type"] == "intelligence_analysis" for row in rows
            ) == 1
            analysis = store.get_deliverable(theme["id"], "intelligence_analysis")
            assert analysis is not None
            assert "Fixture key judgment one." in analysis["content"]

    # Prompts captured show only the interest's own scope and own articles.
    for request in geo_requests:
        text = _request_text(request)
        lowered = text.lower()
        assert "geopolitics" in lowered
        assert "the editorial scope is germany" not in lowered
        assert "editorial scope: germany." not in lowered
        assert "/de-a" not in text
        assert "Germany Wire" not in text
        assert "GERMANY_MARKER" not in text
    geo_all = "\n".join(_request_text(request) for request in geo_requests)
    assert "/geo-a1" in geo_all and "/geo-a2" in geo_all
    assert "GEOPOLITICS_MARKER" in geo_all

    for request in de_requests:
        text = _request_text(request)
        lowered = text.lower()
        assert "germany" in lowered
        assert "geopolitics" not in lowered
        assert "/geo-a" not in text
        assert "Geopolitics Wire" not in text
        assert "GEOPOLITICS_MARKER" not in text
    de_all = "\n".join(_request_text(request) for request in de_requests)
    assert "/de-a1" in de_all and "/de-a2" in de_all
    assert "GERMANY_MARKER" in de_all

    # No social (X/YouTube) content enters prompts or stored articles.
    all_requests = geo_requests + de_requests
    for request in all_requests:
        lowered = _request_text(request).lower()
        for marker in ("twitter.com", "x.com/", "youtube.com", "youtu.be"):
            assert marker not in lowered, marker
    for article in geo_articles + de_articles:
        url = article["url"]
        assert "/feed-" not in url
        assert "twitter.com" not in url and "x.com" not in url
        assert "youtube.com" not in url and "youtu.be" not in url
        assert article.get("source_meta") is None

    geo_result = deliver_run(
        run_id=geo_run, store=store, settings=settings, interest=geo_interest
    )
    de_result = deliver_run(
        run_id=de_run, store=store, settings=settings, interest=de_interest
    )
    geo_files = {path.name: path for path in geo_result["files"]}
    de_files = {path.name: path for path in de_result["files"]}
    assert "market-update.md" in geo_files
    assert "market-update.md" not in de_files
    for name, path in geo_files.items():
        text = path.read_text()
        assert "/de-a" not in text, name
        assert "Germany Wire" not in text, name
        assert "GERMANY_MARKER" not in text, name
        assert "Germany Fixture" not in text, name
    for name, path in de_files.items():
        text = path.read_text()
        assert "/geo-a" not in text, name
        assert "Geopolitics Wire" not in text, name
        assert "GEOPOLITICS_MARKER" not in text, name
        assert "Geo Fixture" not in text, name
    for files in (geo_files, de_files):
        theme_texts = [
            text.read_text()
            for name, text in files.items()
            if name.startswith("theme-")
        ]
        assert len(theme_texts) == 2
        for text in theme_texts:
            assert "## Intelligence Analysis" in text
            assert "Fixture key judgment one." in text
    assert "Geo Fixture One" in geo_files["market-update.md"].read_text()
    assert "/geo-a1" in geo_files["market-update.md"].read_text()
