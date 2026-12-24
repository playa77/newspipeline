"""Morning-briefing controls in the desktop InterestsTab."""

# version: 0.1.0

from copy import deepcopy

import httpx
import pytest

from newspipeline_client.api import ApiClient
from newspipeline_client.widgets.interests_tab import InterestsTab
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qt_app():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app


class FakeClient:
    recipient_id = "alice"

    def __init__(self):
        self.calls = []

    def update_interest(self, name, payload):
        self.calls.append((name, deepcopy(payload)))
        return {}

    def get_interest(self, name):
        return {"overrides": {"name": name}}


def sync_submit(fn, success, error):
    try:
        result = fn()
    except Exception as exc:
        error(str(exc))
    else:
        success(result)


def test_new_controls_load_defaults_and_payload_roundtrips(qt_app):
    tab = InterestsTab()
    tab.refresh = lambda: None
    tab.client = FakeClient()
    assert not tab.enable_market_update.isEnabled()
    assert not tab.market_comprehensiveness.isEnabled()
    assert not tab.market_instruments.isEnabled()
    assert not tab.enable_intelligence_analysis.isEnabled()
    assert not tab.intelligence_rapid_check.isEnabled()
    assert not tab.editorial_scope.isEnabled()

    tab._show_interest({
        "name": "Markets",
        "enable_summary": True,
        "enable_market_update": True,
        "market_comprehensiveness": "detailed",
        "market_instruments": ["dax", "eur_usd"],
        "enable_intelligence_analysis": True,
        "intelligence_rapid_check": True,
        "editorial_scope": "markets",
        "delivery": ["file"],
    })
    assert tab.enable_market_update.isEnabled()
    assert tab.market_comprehensiveness.isEnabled()
    assert tab.market_instruments.isEnabled()
    assert tab.enable_intelligence_analysis.isEnabled()
    assert tab.intelligence_rapid_check.isEnabled()
    assert tab.editorial_scope.isEnabled()
    assert tab.enable_market_update.isChecked() is True
    assert tab.market_comprehensiveness.currentData() == "detailed"
    assert tab.market_instruments.text() == "dax, eur_usd"
    assert tab.enable_intelligence_analysis.isChecked() is True
    assert tab.intelligence_rapid_check.isChecked() is True
    assert tab.editorial_scope.text() == "markets"
    assert tab.market_instruments.placeholderText() == (
        "comma-separated instrument ids (e.g. dax, eur_usd, sp500, us_10y, brent)"
    )
    assert tab.editorial_scope.placeholderText() == (
        "ruhr, germany, geopolitics, markets, or custom scope"
    )
    payload = tab._collect_payload()
    assert payload["enable_market_update"] is True
    assert payload["market_comprehensiveness"] == "detailed"
    assert payload["market_instruments"] == ["dax", "eur_usd"]
    assert payload["enable_intelligence_analysis"] is True
    assert payload["intelligence_rapid_check"] is True
    assert payload["editorial_scope"] == "markets"

    tab._show_interest({"name": "Bare"})
    assert tab.enable_market_update.isChecked() is False
    assert tab.market_comprehensiveness.currentData() == "standard"
    assert tab.market_instruments.text() == ""
    assert tab.enable_intelligence_analysis.isChecked() is False
    assert tab.intelligence_rapid_check.isChecked() is False
    assert tab.editorial_scope.text() == ""
    tab.market_instruments.setText(" dax, brent ,, dax , eur_usd ")
    assert tab._collect_payload()["market_instruments"] == ["dax", "brent", "eur_usd"]

    tab._show_interest(None)
    assert not tab.enable_market_update.isEnabled()
    assert not tab.market_comprehensiveness.isEnabled()
    assert not tab.market_instruments.isEnabled()
    assert not tab.enable_intelligence_analysis.isEnabled()
    assert not tab.intelligence_rapid_check.isEnabled()
    assert not tab.editorial_scope.isEnabled()
    tab.close()


def test_changed_only_sparse_save_sends_new_keys(qt_app, monkeypatch):
    monkeypatch.setattr("newspipeline_client.widgets.interests_tab.submit", sync_submit)
    tab = InterestsTab()
    tab.refresh = lambda: None
    tab.client = FakeClient()
    tab._show_interest({
        "name": "Markets",
        "enable_summary": True,
        "enable_market_update": False,
        "market_comprehensiveness": "standard",
        "market_instruments": [],
        "enable_intelligence_analysis": False,
        "intelligence_rapid_check": False,
        "editorial_scope": "",
        "delivery": ["file"],
    })
    tab.enable_market_update.setChecked(True)
    tab.market_comprehensiveness.setCurrentIndex(
        tab.market_comprehensiveness.findData("concise")
    )
    tab.market_instruments.setText("dax, dax, brent")
    tab.enable_intelligence_analysis.setChecked(True)
    tab.intelligence_rapid_check.setChecked(True)
    tab.editorial_scope.setText("  ruhr  ")
    tab._save()
    assert tab.client.calls == [("Markets", {
        "enable_market_update": True,
        "market_comprehensiveness": "concise",
        "market_instruments": ["dax", "brent"],
        "enable_intelligence_analysis": True,
        "intelligence_rapid_check": True,
        "editorial_scope": "ruhr",
    })]
    tab.close()


def test_paused_notice_respects_market_and_intelligence_only(qt_app):
    tab = InterestsTab()
    tab.refresh = lambda: None
    tab.client = FakeClient()
    tab._show_interest({
        "name": "Markets",
        "enable_summary": False,
        "enable_script": False,
        "enable_script_de": False,
        "enable_brief": False,
        "enable_market_update": True,
        "enable_intelligence_analysis": False,
    })
    assert not tab.paused_notice.isVisibleTo(tab)
    tab.enable_market_update.setChecked(False)
    assert tab.paused_notice.isVisibleTo(tab)
    tab.enable_intelligence_analysis.setChecked(True)
    assert not tab.paused_notice.isVisibleTo(tab)
    tab.enable_intelligence_analysis.setChecked(False)
    assert tab.paused_notice.isVisibleTo(tab)
    tab.close()


def test_morning_briefing_controls_round_trip_through_real_api(qt_app, monkeypatch, tmp_path):
    from newspipeline import config
    from newspipeline.store import Store
    from newspipeline.web.app import create_app

    state = {
        "recipient_defaults": {
            "interest_defaults": {
                "enable_market_update": True,
                "market_comprehensiveness": "detailed",
                "market_instruments": ["dax", "brent"],
                "enable_intelligence_analysis": False,
                "intelligence_rapid_check": False,
                "editorial_scope": "markets",
            },
            "interests": [{"name": "Markets"}],
        },
        "recipients": [
            {"id": "alice", "interest_defaults": {"market_comprehensiveness": "concise"}},
            {"id": "bob", "parent": "alice"},
        ],
    }
    monkeypatch.setattr(config, "load_settings", lambda: deepcopy(state))

    def persist(data):
        state.clear()
        state.update(deepcopy(data))

    monkeypatch.setattr(config, "save_settings", persist)
    store = Store(tmp_path / "news.db")
    server = create_app(store=store).test_client()

    def respond(request):
        response = server.open(
            request.url.raw_path.decode(), method=request.method,
            data=request.content, content_type="application/json",
            base_url="http://127.0.0.1:8421",
        )
        return httpx.Response(
            response.status_code, content=response.data,
            headers={"content-type": "application/json"},
        )

    client = ApiClient("http://127.0.0.1:8421")
    client._client.close()
    client._client = httpx.Client(
        base_url="http://127.0.0.1:8421", transport=httpx.MockTransport(respond)
    )
    monkeypatch.setattr("newspipeline_client.widgets.interests_tab.submit", sync_submit)
    tab = InterestsTab()
    tab.set_client(client.for_recipient("bob"))

    assert tab.enable_market_update.isChecked() is True
    assert tab.market_comprehensiveness.currentData() == "concise"
    assert tab.market_instruments.text() == "dax, brent"
    assert tab.enable_intelligence_analysis.isChecked() is False
    assert tab.intelligence_rapid_check.isChecked() is False
    assert tab.editorial_scope.text() == "markets"

    tab.market_comprehensiveness.setCurrentIndex(
        tab.market_comprehensiveness.findData("detailed")
    )
    tab.market_instruments.setText("dax, eur_usd, dax, brent")
    tab.enable_intelligence_analysis.setChecked(True)
    tab.intelligence_rapid_check.setChecked(True)
    tab.editorial_scope.setText("custom")
    tab._save()

    bob = client.for_recipient("bob").get_interest("Markets")["interest"]
    assert bob["enable_market_update"] is True
    assert bob["market_comprehensiveness"] == "detailed"
    assert bob["market_instruments"] == ["dax", "eur_usd", "brent"]
    assert bob["enable_intelligence_analysis"] is True
    assert bob["intelligence_rapid_check"] is True
    assert bob["editorial_scope"] == "custom"

    alice = client.for_recipient("alice").get_interest("Markets")["interest"]
    assert alice["market_comprehensiveness"] == "concise"
    assert alice["market_instruments"] == ["dax", "brent"]
    assert alice["enable_intelligence_analysis"] is False
    assert alice["editorial_scope"] == "markets"

    raw_bob = next(i for i in state["recipients"][1]["interests"] if i["name"] == "Markets")
    assert set(raw_bob) == {
        "name", "market_comprehensiveness", "market_instruments",
        "enable_intelligence_analysis", "intelligence_rapid_check", "editorial_scope",
    }
    assert tab.market_instruments.text() == "dax, eur_usd, brent"
    assert tab.editorial_scope.text() == "custom"

    tab.close()
    client.close()
    store.close()
