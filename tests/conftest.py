"""Shared fixtures for the guard-test suite (WP9, invariants G1–G5).

- ``isolated_config`` redirects config.SETTINGS_PATH / config.ENV_PATH to a
  tmp dir — the real settings.toml and .env are never touched by tests.
- ``fixture_server`` serves a fixture RSS feed, article HTML pages, deterministic
  market-provider fixtures (ECB XML, FRED CSV, Stooq CSV), and a mock
  OpenAI-compatible /v1/chat/completions endpoint from one local HTTP server,
  capturing every LLM request for inspection.
- ``smtp_server`` is a minimal fake SMTP server capturing messages (the
  unauthenticated path only; authenticated SMTP is T2, untestable locally).
"""

# version: 0.5.0

from __future__ import annotations

import json
import re
import socketserver
import threading
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from newspipeline import config
from newspipeline.store import Store

FEED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Fixture Feed</title>
    <item>
      <title>Article One</title>
      <link>http://127.0.0.1:PORT/a1</link>
      <pubDate>Sat, 08 Aug 2026 06:00:00 +0000</pubDate>
      <description>First fixture article excerpt.</description>
    </item>
    <item>
      <title>Article Two</title>
      <link>http://127.0.0.1:PORT/a2</link>
      <pubDate>Sat, 08 Aug 2026 07:30:00 +0000</pubDate>
      <description>Second fixture article excerpt.</description>
    </item>
  </channel>
</rss>
"""

ARTICLE_HTML = """<html><body><article>
<p>Fixture article body about renewable energy adoption, grid storage,
and the policy shifts driving investment in European energy markets.</p>
</article></body></html>"""

GEOPOLITICS_FEED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Geopolitics Fixture Feed</title>
    <item>
      <title>Geo Fixture One</title>
      <link>http://127.0.0.1:PORT/geo-a1</link>
      <pubDate>Sat, 08 Aug 2026 06:00:00 +0000</pubDate>
      <description>Geopolitics fixture article one excerpt.</description>
    </item>
    <item>
      <title>Geo Fixture Two</title>
      <link>http://127.0.0.1:PORT/geo-a2</link>
      <pubDate>Sat, 08 Aug 2026 07:30:00 +0000</pubDate>
      <description>Geopolitics fixture article two excerpt.</description>
    </item>
  </channel>
</rss>
"""

GERMANY_FEED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Germany Fixture Feed</title>
    <item>
      <title>Germany Fixture One</title>
      <link>http://127.0.0.1:PORT/de-a1</link>
      <pubDate>Sat, 08 Aug 2026 06:00:00 +0000</pubDate>
      <description>Germany fixture article one excerpt.</description>
    </item>
    <item>
      <title>Germany Fixture Two</title>
      <link>http://127.0.0.1:PORT/de-a2</link>
      <pubDate>Sat, 08 Aug 2026 07:30:00 +0000</pubDate>
      <description>Germany fixture article two excerpt.</description>
    </item>
  </channel>
</rss>
"""

GEOPOLITICS_ARTICLE_HTML = """<html><body><article>
<p>GEOPOLITICS_MARKER Fixture article body about international diplomacy
and border talks in the geopolitics fixture scope.</p>
</article></body></html>"""

GERMANY_ARTICLE_HTML = """<html><body><article>
<p>GERMANY_MARKER Fixture article body about federal policy and budget
debates in the Germany fixture scope.</p>
</article></body></html>"""

THEMES = [
    {"title": "Renewable Energy Surge", "description": "Investment in renewables accelerates.", "article_indices": [1, 2]},
    {"title": "Grid Storage Policy", "description": "New policy shifts storage economics.", "article_indices": [1]},
]
THEMES_JSON = json.dumps(THEMES)

MARKET_PAYLOAD = {
    "headline": "Fixture market headline",
    "deck": "Fixture market deck.",
    "headline_points": ["Fixture cross-asset point."],
    "key_moves": [
        {
            "text": "Fixture key move.",
            "observation_ids": [],
            "explanation": "Possible explanation only.",
        }
    ],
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


def _intelligence_payload(user_content: str) -> dict[str, Any]:
    """Build a valid dynamic intelligence payload for the supplied evidence."""
    evidence_ids = re.findall(r"^\[(A\d+)\]$", user_content, re.M)
    if not evidence_ids:
        evidence_ids = list(dict.fromkeys(re.findall(r"A\d+", user_content)))
    if not evidence_ids:
        evidence_ids = ["A1"]

    matrix: dict[str, str] = {}
    for index, evidence_id in enumerate(evidence_ids):
        if len(evidence_ids) == 1:
            label = "I"
        elif index == len(evidence_ids) - 1:
            label = "C"  # non-diagnostic row
        else:
            label = "I"
        matrix[evidence_id] = label

    hypotheses = [
        {
            "id": "H1",
            "text": "Fixture primary hypothesis.",
            "kind": "primary",
            "rank": 1,
            "status": "retained",
            "rejection_reason": "",
            "matrix": dict(matrix),
        },
        {
            "id": "H2",
            "text": "Fixture alternative hypothesis.",
            "kind": "alternative",
            "rank": 2,
            "status": "rejected",
            "rejection_reason": "Fixture rejection reason for the alternative.",
            "matrix": dict(matrix),
        },
        {
            "id": "H3",
            "text": "Fixture null hypothesis of no change.",
            "kind": "null_no_change",
            "rank": 3,
            "status": "rejected",
            "rejection_reason": "Fixture rejection reason for the null case.",
            "matrix": dict(matrix),
        },
        {
            "id": "H4",
            "text": "Fixture deception hypothesis.",
            "kind": "deception",
            "rank": 4,
            "status": "retained",
            "rejection_reason": "",
            "matrix": dict(matrix),
        },
    ]

    return {
        "bottom_line": {
            "judgment": "Fixture bottom line judgment.",
            "probability": "70%",
            "confidence": "Moderate",
            "confidence_basis": "Fixture confidence basis.",
        },
        "question": {
            "question": "Fixture intelligence question?",
            "resolution_criteria": "Fixture resolution criteria.",
            "resolution_criteria_note": "",
            "awareness": "Fixture awareness statement.",
            "estimative": True,
            "cloud_like": False,
            "unfalsifiable": False,
            "insider_concealed": False,
            "horizon_years": 1,
            "refusal_test_failed": "",
        },
        "key_judgments": [
            {"text": "Fixture key judgment one.", "probability": "70%"},
            {"text": "Fixture key judgment two.", "probability": "60%"},
            {"text": "Fixture key judgment three.", "probability": "65%"},
        ],
        "evidence": {
            "items": [
                {
                    "evidence_id": evidence_id,
                    "item": f"Fixture evidence item {evidence_id}",
                    "reliability_access": "Fixture reliability and access.",
                    "supports": "Fixture support for the assessment.",
                    "rules_out": "Fixture alternative ruled out.",
                }
                for evidence_id in evidence_ids
            ],
            "strongest": f"Fixture strongest evidence {evidence_ids[0]}.",
            "thinnest": f"Fixture thinnest evidence {evidence_ids[-1]}.",
        },
        "competing_hypotheses": {
            "hypotheses": hypotheses,
            "deception_not_applicable_reason": "",
            "ranking": "Fixture least-inconsistent ranking.",
        },
        "assumptions": [
            {
                "assumption": "Fixture supported assumption.",
                "status": "S",
                "if_false": "Fixture consequence if false.",
                "falsifier": "Fixture observable falsifier.",
            },
            {
                "assumption": "Fixture contested assumption.",
                "status": "C",
                "if_false": "Fixture consequence if false.",
                "falsifier": "Fixture observable falsifier.",
            },
            {
                "assumption": "Fixture unsupported assumption.",
                "status": "U",
                "if_false": "Fixture consequence if false.",
                "falsifier": "Fixture observable falsifier.",
            },
        ],
        "unsupported_assumption_note": "",
        "premortem": [
            {
                "cause": "Fixture accepted cause.",
                "disposition": "accepted",
                "reason": "Fixture reason for acceptance.",
            },
            {
                "cause": "Fixture mitigated cause.",
                "disposition": "mitigated",
                "reason": "Fixture reason for mitigation.",
            },
            {
                "cause": "Fixture rejected cause.",
                "disposition": "rejected",
                "reason": "Fixture reason for rejection.",
            },
        ],
        "alternatives": {
            "applicable": True,
            "explanation": "",
            "drivers": [
                "Fixture driver one",
                "Fixture driver two",
                "Fixture driver three",
            ],
            "scenarios": [
                {
                    "name": "Fixture mainline scenario",
                    "role": "mainline",
                    "description": "Fixture mainline scenario description.",
                },
                {
                    "name": "Fixture downside scenario",
                    "role": "downside",
                    "description": "Fixture downside scenario description.",
                },
                {
                    "name": "Fixture upside scenario",
                    "role": "upside",
                    "description": "Fixture upside scenario description.",
                },
                {
                    "name": "Fixture frame break scenario",
                    "role": "frame_break",
                    "description": "Fixture frame break scenario description.",
                },
            ],
            "nightmare": {
                "name": "Fixture nightmare scenario",
                "description": "Fixture nightmare scenario description.",
            },
        },
        "indicators": {
            "applicable": True,
            "explanation": "",
            "items": [
                {
                    "indicator": f"Fixture indicator {index}",
                    "definition": "Fixture indicator definition.",
                    "threshold": "Fixture indicator threshold.",
                    "source": "Fixture indicator source.",
                    "review_date": review_date,
                    "discriminates": "Fixture mainline vs downside.",
                }
                for index, review_date in enumerate(
                    (
                        "2026-09-15",
                        "2026-10-01",
                        "2026-10-15",
                        "2026-11-01",
                        "2026-11-15",
                    ),
                    1,
                )
            ],
        },
        "what_would_change": [
            {
                "observable": "Fixture dated observable one.",
                "date": "2026-09-15",
            },
            {
                "observable": "Fixture dated observable two.",
                "date": "2026-10-15",
            },
        ],
        "gaps": [
            {
                "gap": "Fixture gap one.",
                "state": "not_happening",
                "where": "Fixture gap location one.",
            },
            {
                "gap": "Fixture gap two.",
                "state": "never_sought",
                "where": "Fixture gap location two.",
            },
        ],
        "confidence_caveats": {
            "probability_note": "Fixture probability note.",
            "confidence_basis": "Fixture confidence basis note.",
            "limits": "Fixture limits note.",
        },
        "base_rate": {
            "reference_class": "Fixture scheduled reviews",
            "rate": "60%",
            "benchmark": "Fixture no-change baseline",
        },
    }


# ---- market provider fixtures ------------------------------------------------

# currency -> (previous rate, latest rate)
_ECB_RATES = {
    "USD": ("1.1600", "1.1580"),
    "GBP": ("0.8500", "0.8550"),
    "JPY": ("170.00", "171.50"),
    "CNY": ("7.8000", "7.8100"),
    "INR": ("95.00", "95.50"),
    "IDR": ("17000.00", "17100.00"),
    "MYR": ("4.9000", "4.9200"),
    "PHP": ("61.0000", "61.2000"),
    "SGD": ("1.4500", "1.4550"),
    "THB": ("38.0000", "38.2000"),
    "KRW": ("1500.00", "1505.00"),
    "TRY": ("35.0000", "35.2000"),
    "ILS": ("4.1000", "4.1200"),
}

# series -> (previous value, latest value)
_FRED_SERIES = {
    "DGS10": ("4.20", "4.28"),
    "DGS2": ("4.00", "4.06"),
    "DGS30": ("4.50", "4.55"),
    "T10Y2Y": ("0.20", "0.22"),
    "SP500": ("5900.00", "5950.00"),
    "NASDAQCOM": ("19000.00", "19150.00"),
    "DOWJONES": ("42000.00", "42100.00"),
    "VIXCLS": ("15.00", "16.20"),
    "DCOILBRENTEU": ("72.00", "74.50"),
    "DCOILWTICO": ("68.00", "70.20"),
    "DEXRUS": ("90.00", "92.50"),
}

# symbol -> (previous close, latest close, latest-row age in days)
_STOOQ_SERIES = {
    "^dax": ("19000.00", "19200.00", 1),
    "^stx50": ("4950.00", "4960.00", 1),
    "xauusd": ("2000.00", "2010.00", 10),  # deliberately stale fixture
    "btcusd": ("90000.00", "92600.00", 1),
}


def _market_dates(latest_age_days: int) -> tuple[date, date]:
    latest = datetime.now(UTC).date() - timedelta(days=latest_age_days)
    return latest - timedelta(days=1), latest


def _ecb_fixture_xml() -> bytes:
    previous_date, latest_date = _market_dates(1)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" '
        'xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">',
        "  <Cube>",
    ]
    for observed, index in ((previous_date, 0), (latest_date, 1)):
        lines.append(f'    <Cube time="{observed.isoformat()}">')
        for currency, rates in _ECB_RATES.items():
            lines.append(f'      <Cube currency="{currency}" rate="{rates[index]}"/>')
        lines.append("    </Cube>")
    lines.extend(["  </Cube>", "</gesmes:Envelope>"])
    return "\n".join(lines).encode()


def _fred_fixture_csv(series: str) -> bytes | None:
    values = _FRED_SERIES.get(series)
    if values is None:
        return None
    previous_date, latest_date = _market_dates(1)
    return (
        f"observation_date,{series}\n"
        f"{previous_date.isoformat()},{values[0]}\n"
        f"{latest_date.isoformat()},{values[1]}\n"
    ).encode()


def _stooq_fixture_csv(symbol: str) -> bytes | None:
    values = _STOOQ_SERIES.get(symbol)
    if values is None:
        return None
    previous_close, latest_close, latest_age = values
    previous_date, latest_date = _market_dates(latest_age)
    return (
        "Date,Open,High,Low,Close,Volume\n"
        f"{previous_date.isoformat()},{previous_close},{previous_close},"
        f"{previous_close},{previous_close},1000\n"
        f"{latest_date.isoformat()},{latest_close},{latest_close},"
        f"{latest_close},{latest_close},1200\n"
    ).encode()


def _market_response(path: str) -> tuple[int, bytes, str]:
    """Return (status, body, content-type) for a /market/ fixture path."""
    if path.startswith("/market/error/"):
        return 500, b"market provider error", "text/plain"
    if path.startswith("/market/missing/"):
        return 404, b"market provider missing", "text/plain"
    if path == "/market/ecb-hist.xml":
        return 200, _ecb_fixture_xml(), "application/xml"
    if path.startswith("/market/fred/") and path.endswith(".csv"):
        series = path[len("/market/fred/"):-4]
        body = _fred_fixture_csv(series)
        if body is not None:
            return 200, body, "text/csv"
    if path.startswith("/market/stooq/") and path.endswith(".csv"):
        symbol = path[len("/market/stooq/"):-4]
        body = _stooq_fixture_csv(symbol)
        if body is not None:
            return 200, body, "text/csv"
    return 404, b"not found", "text/plain"


# ---- fixture HTTP server (feed + articles + mock LLM) ------------------------

class _FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        market_path = unquote(self.path.split("?", 1)[0])
        if market_path.startswith("/market/"):
            self.server.market_requests += 1
            status, body, ctype = _market_response(market_path)
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/feed.xml":
            body = FEED_XML.replace("PORT", str(self.server.server_port)).encode()
            ctype = "application/rss+xml"
        elif self.path == "/feed-geopolitics.xml":
            body = GEOPOLITICS_FEED_XML.replace(
                "PORT", str(self.server.server_port)
            ).encode()
            ctype = "application/rss+xml"
        elif self.path == "/feed-germany.xml":
            body = GERMANY_FEED_XML.replace(
                "PORT", str(self.server.server_port)
            ).encode()
            ctype = "application/rss+xml"
        elif self.path in ("/a1", "/a2"):
            body = ARTICLE_HTML.encode()
            ctype = "text/html"
        elif self.path in ("/geo-a1", "/geo-a2"):
            body = GEOPOLITICS_ARTICLE_HTML.encode()
            ctype = "text/html"
        elif self.path in ("/de-a1", "/de-a2"):
            body = GERMANY_ARTICLE_HTML.encode()
            ctype = "text/html"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        self.server.captured_llm_requests.append({
            "path": self.path,
            "headers": dict(self.headers),
            "body": body,
        })
        # Each stage answers with the JSON object its prompt specifies; the
        # mock keys on the schema named in the prompt so every stage gets a
        # shape-valid answer. Anything unrecognized gets plain text, which
        # exercises compose.py's prose fallback.
        user_content = body["messages"][-1]["content"]
        if '"key_judgments"' in user_content and '"competing_hypotheses"' in user_content:
            content = json.dumps(_intelligence_payload(user_content))
        elif '"headline_points"' in user_content and '"key_moves"' in user_content:
            content = json.dumps(MARKET_PAYLOAD)
        elif '"article_indices"' in user_content:
            content = THEMES_JSON
        elif '"theme_number"' in user_content:
            numbers = re.findall(r"^## (\d+)\.", user_content, re.M)
            content = json.dumps({
                "headline": "Fixture brief headline",
                "deck": "Fixture brief deck sentence.",
                "sections": [
                    {
                        "theme_number": int(n),
                        "heading": f"Fixture topic {n}",
                        "paragraphs": [f"Synthesized fixture text for topic {n}."],
                    }
                    for n in numbers
                ],
                "what_to_watch": ["Fixture open question"],
            })
        elif '"headline"' in user_content and '"paragraphs"' in user_content:
            content = json.dumps({
                "headline": "Fixture summary headline",
                "deck": "Fixture summary deck sentence.",
                "paragraphs": [
                    "Fixture paragraph one about the development.",
                    "Fixture paragraph two with the context.",
                ],
            })
        elif '"sections"' in user_content and '"heading"' in user_content:
            content = json.dumps({
                "sections": [
                    {"heading": "Cold open", "paragraphs": ["Fixture cold open text."]},
                    {"heading": "Intro", "paragraphs": ["Fixture intro text."]},
                ]
            })
        else:
            content = f"Generated fixture content for model {body.get('model')}."
        payload = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": content}}]
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture
def fixture_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
    server.captured_llm_requests = []
    server.market_requests = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


# ---- fake SMTP server --------------------------------------------------------

class _SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 fake ESMTP\r\n")
        rcpt: list[str] = []
        data_lines: list[bytes] = []
        in_data = False
        while True:
            line = self.rfile.readline()
            if not line:
                break
            if in_data:
                if line in (b".\r\n", b".\n"):
                    in_data = False
                    self.server.captured_emails.append({
                        "rcpt": list(rcpt),
                        "data": b"".join(data_lines).decode(),
                    })
                    self.wfile.write(b"250 queued\r\n")
                else:
                    data_lines.append(line)
                continue
            text = line.decode(errors="replace").strip()
            cmd = text.split(" ", 1)[0].upper()
            if cmd in ("EHLO", "HELO"):
                self.wfile.write(b"250-fake\r\n250 OK\r\n")
            elif cmd == "MAIL":
                rcpt.clear()
                self.wfile.write(b"250 OK\r\n")
            elif cmd == "RCPT":
                rcpt.append(text.split(":", 1)[1].strip().strip("<>"))
                self.wfile.write(b"250 OK\r\n")
            elif cmd == "DATA":
                in_data = True
                data_lines.clear()
                self.wfile.write(b"354 go ahead\r\n")
            elif cmd == "RSET":
                rcpt.clear()
                self.wfile.write(b"250 OK\r\n")
            elif cmd == "STARTTLS":
                # Refuse loudly: this fake never negotiates TLS, and a test
                # routing the authenticated path here must fail clearly.
                self.wfile.write(b"454 TLS not available\r\n")
            elif cmd == "QUIT":
                self.wfile.write(b"221 bye\r\n")
                break
            else:
                self.wfile.write(b"250 OK\r\n")


@pytest.fixture
def smtp_server():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SMTPHandler)
    server.daemon_threads = True
    server.captured_emails = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


# ---- config / store fixtures -------------------------------------------------

@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Redirect settings.toml and .env to tmp; clear secret env vars."""
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "settings.toml")
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    monkeypatch.delenv("NEWS_API_KEY", raising=False)
    monkeypatch.delenv("NEWS_SMTP_PASSWORD", raising=False)
    return config


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "news.db")
    yield s
    s.close()


# ---- settings / interest factories -------------------------------------------

def make_settings(http_port: int, output_dir: Path, **overrides: Any) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "global": {
            "api_base_url": f"http://127.0.0.1:{http_port}/v1",
            "default_model": "fixture/default-model",
            "timezone": "Europe/Berlin",
            "output_dir": str(output_dir),
            "models": {"analysis": "", "generation": "", "brief": ""},
            "reasoning": {"effort": ""},
        },
        "smtp": {"host": "localhost", "port": 25, "user": "", "sender": "newspipeline@test.local"},
        "user": {"email": ""},
        "interests": [],
    }
    for key, value in overrides.items():
        settings[key].update(value)
    return settings


def make_interest(http_port: int, delivery: list[str], **overrides: Any) -> dict[str, Any]:
    interest: dict[str, Any] = {
        "name": "guard-fixture",
        "start_time": "04:00",
        "interval_hours": 24,
        "max_themes": 5,
        "enable_summary": True,
        "enable_script": True,
        "enable_script_de": True,
        "enable_brief": True,
        "delivery": delivery,
        "email_recipient": "",
        "input_data_length_mode": "full_article",
        "feeds": [{"name": "Fixture Feed", "url": f"http://127.0.0.1:{http_port}/feed.xml", "category": "news"}],
    }
    interest.update(overrides)
    return interest
