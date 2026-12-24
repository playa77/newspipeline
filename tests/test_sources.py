"""Phase 1 source catalog tests: factual metadata, coverage, feeds, phase gate."""

# version: 0.1.0

from __future__ import annotations

import re

from newspipeline import scopes, sources


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


NAMED_SOURCES = [
    # 10.1 Ruhr area
    "WAZ", "Ruhr Nachrichten", "Westfälische Rundschau", "WDR Ruhrgebiet",
    "Westfalenpost", "Regionalverband Ruhr", "opendata.ruhr", "VRR",
    # 10.2 Germany
    "Tagesschau", "ZDF heute", "Deutschlandfunk", "Deutsche Welle", "dpa",
    "Süddeutsche Zeitung", "Frankfurter Allgemeine Zeitung", "Die Zeit", "taz",
    "Welt", "Der Spiegel", "Handelsblatt", "Bundestag", "Bundesrat",
    "Federal Government", "Destatis", "Bundesbank",
    # 10.3 Western and international
    "Reuters", "AP", "AFP", "BBC", "France 24", "Euronews", "Financial Times",
    "The Economist", "Bloomberg", "The Wall Street Journal", "The New York Times",
    "The Washington Post", "Politico Europe", "NATO", "European Commission",
    "European Parliament", "European Council", "ABC", "The Sydney Morning Herald",
    "The Age", "The Australian",
    # 10.4 Russia
    "Kommersant", "RBC", "Interfax", "Vedomosti", "TASS", "RIA Novosti", "RT",
    "Meduza", "Novaya Gazeta Europe", "The Moscow Times", "The Insider",
    "Mediazona", "Kremlin", "Russian Foreign Ministry", "Russian Defence Ministry",
    # 10.5 China and Hong Kong
    "South China Morning Post", "Caixin", "Caixin Global", "Hong Kong Free Press",
    "RTHK", "Initium Media", "Sixth Tone", "Xinhua", "CGTN", "China Daily",
    "Global Times", "Chinese Foreign Ministry", "State Council",
    # 10.6 Taiwan
    "Focus Taiwan", "Central News Agency", "CommonWealth Magazine",
    "United Daily News", "Liberty Times", "Taipei Times", "Taiwan News",
    "The News Lens",
    # 10.7 Japan
    "Nikkei", "Nikkei Asia", "The Asahi Shimbun", "The Mainichi Shimbun",
    "The Yomiuri Shimbun", "Kyodo News", "The Japan Times", "NHK",
    "Sankei Shimbun",
    # 10.8 South and North Korea
    "Yonhap News Agency", "The Hankyoreh", "Korea JoongAng Daily",
    "The Chosun Ilbo", "The Dong-A Ilbo", "The Korea Herald", "NK News",
    "Daily NK", "KCNA",
    # 10.9 Southeast Asia
    "The Straits Times", "CNA", "The Business Times", "Kompas", "Tempo",
    "The Jakarta Post", "detik", "Antara", "Malaysiakini", "The Star",
    "Free Malaysia Today", "New Straits Times", "Philippine Daily Inquirer",
    "Rappler", "The Philippine Star", "GMA News", "ABS-CBN News",
    "Bangkok Post", "The Nation Thailand", "Thai PBS World", "Khaosod English",
    "Prachatai", "VnExpress", "Tuổi Trẻ", "Thanh Niên", "Vietnam News Agency",
    "The Irrawaddy", "Myanmar Now", "Mizzima", "Democratic Voice of Burma",
    "Phnom Penh Post", "CamboJA News", "Khmer Times",
    # 10.10 South Asia
    "The Hindu", "The Indian Express", "Hindustan Times", "The Times of India",
    "NDTV", "The Telegraph", "Deccan Herald", "Scroll", "The Wire", "ThePrint",
    "NewsLaundry", "Economic Times", "Mint", "Business Standard", "Dawn",
    "The Express Tribune", "The News International", "Geo News",
    "Business Recorder", "Prothom Alo", "The Daily Star", "bdnews24",
    "Dhaka Tribune", "New Age", "The Sunday Times", "Daily FT", "Daily Mirror",
    "News 1st", "The Kathmandu Post", "The Himalayan Times", "Onlinekhabar",
    "Nepali Times", "TOLOnews", "Pajhwok Afghan News", "Amu TV",
    "Hasht-e Subh Daily",
    # 10.11 Middle East
    "Al Jazeera", "Al Arabiya", "Asharq Al-Awsat", "Arab News", "The National",
    "Al-Monitor", "Middle East Eye", "The New Arab", "Haaretz",
    "The Times of Israel", "The Jerusalem Post", "Ynet", "Israel Hayom", "WAFA",
    "Ma'an News Agency", "IRNA", "Press TV", "Tehran Times",
    "Iran International", "IranWire", "Radio Farda", "Anadolu Agency",
    "TRT World", "Hürriyet", "Daily Sabah", "T24", "Bianet",
    "L'Orient Today", "L'Orient-Le Jour", "Naharnet", "Al-Akhbar",
    "Shafaq News", "Rudaw", "Enab Baladi", "Al-Masirah",
    # 10.12 market-reference sources
    "European Central Bank", "FRED", "Federal Reserve", "US Treasury",
    "Eurostat",
]


def test_catalog_covers_spec_groups_and_named_sources():
    assert len(sources.CATALOG) >= 150
    ids = [e.id for e in sources.CATALOG]
    names = [e.name for e in sources.CATALOG]
    assert len(ids) == len(set(ids))
    assert len(names) == len(set(names))

    all_names = {_norm(e.name) for e in sources.CATALOG}
    missing = [name for name in NAMED_SOURCES if not any(_norm(name) in n for n in all_names)]
    assert not missing, f"catalog omits named sources: {missing}"

    # Every spec group 10.1–10.12 has representative entries.
    def find(name: str) -> sources.SourceEntry:
        target = _norm(name)
        return next(e for e in sources.CATALOG if target in _norm(e.name))

    assert "ruhr" in find("WAZ").scopes
    assert "germany" in find("Tagesschau").scopes
    assert "geopolitics" in find("Reuters").scopes
    assert "geopolitics" in find("Kremlin").scopes
    assert "geopolitics" in find("Hong Kong Free Press").scopes
    assert "geopolitics" in find("Focus Taiwan").scopes
    assert "geopolitics" in find("NHK").scopes
    assert "geopolitics" in find("KCNA").scopes
    assert "geopolitics" in find("The Straits Times").scopes
    assert "geopolitics" in find("The Hindu").scopes
    assert "geopolitics" in find("Al Jazeera").scopes
    assert "markets" in find("European Central Bank").scopes
    assert "markets" in find("Reuters").scopes
    assert "markets" in find("South China Morning Post").scopes

    countries = {e.country for e in sources.CATALOG}
    for required in (
        "Germany", "United Kingdom", "United States", "France", "Russia",
        "China", "Hong Kong", "Taiwan", "Japan", "South Korea", "North Korea",
        "Singapore", "Indonesia", "Malaysia", "Philippines", "Thailand",
        "Vietnam", "Myanmar", "Cambodia", "India", "Pakistan", "Bangladesh",
        "Sri Lanka", "Nepal", "Afghanistan", "Qatar", "Israel", "Palestine",
        "Iran", "Turkey", "Lebanon", "Iraq", "Syria", "Yemen", "Australia",
    ):
        assert required in countries, f"missing country coverage: {required}"


def test_catalog_metadata_is_factual_not_credibility():
    forbidden = ("credibility", "quality_tier", "bias", "left", "right")
    seen_statuses = set()
    for entry in sources.CATALOG:
        record = entry.to_dict()
        assert entry.status in sources.STATUS_VALUES
        assert entry.content_type in sources.CONTENT_TYPE_VALUES
        assert entry.syndication in sources.SYNDICATION_VALUES
        assert entry.scopes
        assert set(entry.scopes) <= set(sources.SCOPE_KEYS)
        assert entry.country and entry.region and entry.language
        assert "africa" not in entry.country.lower()
        assert "africa" not in entry.region.lower()
        assert "latin" not in entry.country.lower()
        assert "latin" not in entry.region.lower()
        for key, value in record.items():
            text = f"{key} {value}".lower()
            for term in forbidden:
                assert term not in text, f"forbidden metadata term {term!r} in {record}"
        assert entry.status not in sources.PHASE2_SOURCE_TYPES
        seen_statuses.add(entry.status)

    assert seen_statuses == {s for s in sources.STATUS_VALUES if s}

    groups = {
        "official/state": {"official", "state"},
        "commercial": {"commercial"},
        "public_service": {"public_service"},
        "independent/exile/opposition/specialist": {
            "independent", "exile", "opposition", "specialist",
        },
    }
    for scope in ("ruhr", "germany", "geopolitics"):
        statuses = {e.status for e in sources.catalog_by_scope(scope)}
        for label, group in groups.items():
            assert statuses & group, f"{scope} lacks {label} status"

    geo = sources.catalog_by_scope("geopolitics")
    western = {
        "United States", "United Kingdom", "France", "Germany", "Canada",
        "Australia", "Italy", "Spain", "Netherlands", "Belgium",
    }
    non_western = {
        "Russia", "China", "Hong Kong", "Iran", "India", "Pakistan",
        "Indonesia", "Malaysia", "Thailand", "Vietnam", "Myanmar", "Qatar",
        "Saudi Arabia", "United Arab Emirates", "Turkey", "Lebanon", "Iraq",
        "Syria", "Yemen", "Palestine",
    }
    geo_countries = {e.country for e in geo}
    assert geo_countries & western
    assert geo_countries & non_western
    geo_statuses = {e.status for e in geo}
    assert geo_statuses & {"official", "state"}
    assert geo_statuses & {"independent", "exile", "opposition"}


def test_catalog_feed_subset_spans_phases():
    feed_urls = [e.feed_url for e in sources.CATALOG if e.feed_url]
    assert all(url.startswith(("http://", "https://")) for url in feed_urls)
    assert len(feed_urls) == len(set(feed_urls))

    minimums = {"ruhr": 3, "germany": 4, "geopolitics": 6, "markets": 2}
    for scope, minimum in minimums.items():
        feeds = [e for e in sources.catalog_by_scope(scope) if e.feed_url]
        assert len(feeds) >= minimum, f"{scope} has only {len(feeds)} feeds"

    geo_feeds = [e for e in sources.catalog_by_scope("geopolitics") if e.feed_url]
    assert {e.status for e in geo_feeds} & {"official", "state"}
    assert {e.status for e in geo_feeds} & {"independent", "exile", "opposition"}


def test_feed_from_catalog_carries_metadata():
    entry = sources.catalog_entry("waz")
    assert entry is not None
    feed = sources.feed_from_catalog(entry)
    assert feed["name"] == entry.name
    assert feed["url"] == entry.feed_url
    assert feed["category"] == ""
    assert feed["source_id"] == entry.id
    for field in sources.METADATA_FIELDS:
        assert field in feed
    assert feed["country"] == "Germany"
    assert feed["language"] == "de"
    assert feed["status"] in sources.STATUS_VALUES

    assert entry.feed() == feed

    metadata = sources.feed_metadata({
        "name": "X", "url": "https://example.com/rss",
        "source_id": "waz", "country": "Germany", "region": "",
        "language": "de", "ownership": "", "affiliation": "",
        "status": "commercial", "content_type": "news_reporting",
        "syndication": "original",
    })
    assert metadata == {
        "source_id": "waz", "country": "Germany", "language": "de",
        "status": "commercial", "content_type": "news_reporting",
        "syndication": "original",
    }
    assert sources.feed_metadata({}) == {}

    assert sources.catalog_entry("WAZ") is entry
    assert sources.catalog_entry("Ruhr Nachrichten") is not None
    assert sources.catalog_entry("does-not-exist") is None
    assert len(sources.catalog_by_scope("ruhr")) >= 3
    assert all("ruhr" in d["scopes"] for d in sources.catalog_dicts("ruhr"))
    assert len(sources.catalog_dicts()) == len(sources.CATALOG)


def test_phase2_x_youtube_are_rejected_by_catalog_schema():
    """Phase 2 gate: no X/YouTube source type is accepted in Phase 1."""
    assert sources.PHASE2_SOURCE_TYPES == frozenset({"x", "youtube"})
    for entry in sources.CATALOG:
        assert entry.status not in sources.PHASE2_SOURCE_TYPES
        assert entry.content_type not in ("x_post", "youtube")
        assert "x_post" not in entry.content_type
        assert "youtube" not in entry.content_type
    assert sources.is_phase1_metadata({"content_type": "x_post"}) is False
    assert sources.is_phase1_metadata({"source_kind": "youtube"}) is False
    assert sources.is_phase1_metadata({"platform": "x"}) is False
    assert sources.is_phase1_metadata({"source_id": "youtube"}) is False
    assert sources.is_phase1_metadata(sources.feed_metadata(
        sources.feed_from_catalog(sources.catalog_entry("waz"))
    )) is True


def test_scope_guidance_covers_editorial_requirements():
    for key in sources.SCOPE_KEYS:
        stages = scopes.SCOPE_GUIDANCE[key]
        for stage in ("analyze", "summary", "script", "script_de", "brief"):
            assert isinstance(stages.get(stage), str) and stages[stage].strip()

    ruhr = scopes.SCOPE_GUIDANCE["ruhr"]["analyze"]
    assert "single-city" in ruhr and "entire Ruhr area" in ruhr
    for phrase in ("municipal", "industry", "transport", "policing", "education"):
        assert phrase in ruhr

    germany = scopes.SCOPE_GUIDANCE["germany"]["analyze"]
    for phrase in (
        "federal politics", "economic", "courts", "social policy",
        "state-level", "direct German impact", "German national news",
        "European or world news",
    ):
        assert phrase in germany

    geo = scopes.SCOPE_GUIDANCE["geopolitics"]["analyze"]
    for phrase in (
        "unverified", "actors", "stated positions", "strategic context",
        "Western and non-Western", "disputed claims", "missing evidence",
        "upcoming decisions", "official statements", "commentary",
        "intelligence judgments", "West versus rest", "article volume",
    ):
        assert phrase in geo

    markets = scopes.SCOPE_GUIDANCE["markets"]["analyze"]
    for phrase in (
        "Germany and Europe", "North American", "Russian", "Middle Eastern",
        "East Asian", "Southeast Asian", "South Asian", "cross-asset",
        "sourced observations", "personalized trading instructions",
    ):
        assert phrase in markets

    for stage in ("analyze", "brief", "summary"):
        geo_stage = scopes.SCOPE_GUIDANCE["geopolitics"][stage]
        for phrase in (
            "Attribute every claim", "commentary", "official statements",
            "repetition", "corroboration", "artificial consensus",
            "disagreements", "missing material",
        ):
            assert phrase.lower() in geo_stage.lower()

    interest = {"editorial_scope": " Geopolitics "}
    assert scopes.scope_key(interest) == "geopolitics"
    assert scopes.guidance_for(interest, "analyze") == scopes.SCOPE_GUIDANCE["geopolitics"]["analyze"]
    custom = {"editorial_scope": "Climate policy"}
    assert scopes.scope_key(custom) == ""
    assert scopes.guidance_for(custom, "analyze") == "Editorial scope: Climate policy."
    assert scopes.guidance_for({}, "analyze") == ""
    assert scopes.guidance_for({"editorial_scope": "  "}, "brief") == ""
