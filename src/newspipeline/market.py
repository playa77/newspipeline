"""Sourced market observations and selection for the Markets market update.

This module is the deterministic half of the market-update deliverable:
- a fixed catalog of instruments (ECB FX reference rates, FRED series, Stooq
  daily closes), with unit/region/asset-class metadata;
- pure parsers that compute values, changes and percentage changes with
  ``decimal.Decimal`` (never a language model);
- collection through one shared ``PolitenessLayer`` with provider failures
  disclosed as unavailable instruments rather than raised;
- comprehensiveness selection (concise/standard/detailed) and deterministic
  derived spreads.

Every observation carries its observation date, comparison period, market
status, delay label and staleness flag so the composed update can disclose
data freshness plainly.
"""

# version: 0.1.0

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from newspipeline import sources
from newspipeline.politeness import PolitenessLayer

REQUEST_MIN_GAP_SECONDS = 2.0
ECB_HIST_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
FRED_CSV_URL_TEMPLATE = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
STOOQ_CSV_URL_TEMPLATE = "https://stooq.com/q/d/l/?s={symbol}&i=d"
STALE_AFTER_DAYS = 4

ECB_SOURCE_NAME = "European Central Bank"
ECB_MARKET_STATUS = "daily reference rate (not real-time)"
FRED_SOURCE_NAME = "FRED, Federal Reserve Bank of St. Louis"
FRED_MARKET_STATUS = "official series (end-of-day, delayed)"
STOOQ_SOURCE_NAME = "Stooq"
STOOQ_MARKET_STATUS = "end-of-day close (commercial data vendor, delayed)"


@dataclass(frozen=True)
class Instrument:
    id: str
    label: str
    asset_class: str
    region: str
    unit: str
    provider: str
    provider_ref: str
    decimals: int


def _ecb_fx(currency: str, region: str, decimals: int = 4) -> Instrument:
    return Instrument(
        id=f"eur_{currency.lower()}",
        label=f"EUR/{currency}",
        asset_class="fx",
        region=region,
        unit="units per EUR",
        provider="ecb",
        provider_ref=currency,
        decimals=decimals,
    )


INSTRUMENTS: dict[str, Instrument] = {
    # Germany / Europe primary instruments
    "dax": Instrument("dax", "DAX", "index", "Germany", "points", "stooq", "^dax", 2),
    "euro_stoxx_50": Instrument(
        "euro_stoxx_50", "Euro Stoxx 50", "index", "Europe", "points",
        "stooq", "^stx50", 2,
    ),
    # ECB euro reference rates
    "eur_usd": _ecb_fx("USD", "North America"),
    "eur_gbp": _ecb_fx("GBP", "Europe"),
    "eur_jpy": _ecb_fx("JPY", "East Asia", 2),
    "eur_cny": _ecb_fx("CNY", "East Asia"),
    "eur_inr": _ecb_fx("INR", "South Asia"),
    "eur_idr": _ecb_fx("IDR", "Southeast Asia", 2),
    "eur_myr": _ecb_fx("MYR", "Southeast Asia"),
    "eur_php": _ecb_fx("PHP", "Southeast Asia"),
    "eur_sgd": _ecb_fx("SGD", "Southeast Asia"),
    "eur_thb": _ecb_fx("THB", "Southeast Asia"),
    "eur_krw": _ecb_fx("KRW", "East Asia", 2),
    "eur_try": _ecb_fx("TRY", "Middle East"),
    "eur_ils": _ecb_fx("ILS", "Middle East"),
    # Russia / US rates / US indices / commodities via FRED
    "usd_rub": Instrument(
        "usd_rub", "USD/RUB", "fx", "Russia", "RUB per USD",
        "fred", "DEXRUS", 4,
    ),
    "us_10y": Instrument(
        "us_10y", "US 10Y Treasury yield", "rates", "North America", "%",
        "fred", "DGS10", 2,
    ),
    "us_2y": Instrument(
        "us_2y", "US 2Y Treasury yield", "rates", "North America", "%",
        "fred", "DGS2", 2,
    ),
    "us_30y": Instrument(
        "us_30y", "US 30Y Treasury yield", "rates", "North America", "%",
        "fred", "DGS30", 2,
    ),
    "us_10y_2y": Instrument(
        "us_10y_2y", "US 10Y–2Y spread", "rates", "North America", "pp",
        "fred", "T10Y2Y", 2,
    ),
    "sp500": Instrument(
        "sp500", "S&P 500", "index", "North America", "points",
        "fred", "SP500", 2,
    ),
    "nasdaq": Instrument(
        "nasdaq", "Nasdaq Composite", "index", "North America", "points",
        "fred", "NASDAQCOM", 2,
    ),
    "dow_jones": Instrument(
        "dow_jones", "Dow Jones Industrial Average", "index", "North America",
        "points", "fred", "DOWJONES", 2,
    ),
    "vix": Instrument(
        "vix", "CBOE Volatility Index (VIX)", "index", "North America",
        "points", "fred", "VIXCLS", 2,
    ),
    "brent": Instrument(
        "brent", "Brent crude", "commodity", "Global", "USD/bbl",
        "fred", "DCOILBRENTEU", 2,
    ),
    "wti": Instrument(
        "wti", "WTI crude", "commodity", "Global", "USD/bbl",
        "fred", "DCOILWTICO", 2,
    ),
    # Stooq daily closes
    "gold": Instrument(
        "gold", "Gold (XAU/USD)", "commodity", "Global",
        "USD per troy ounce", "stooq", "xauusd", 2,
    ),
    "bitcoin": Instrument(
        "bitcoin", "Bitcoin (BTC/USD)", "crypto", "Global", "USD",
        "stooq", "btcusd", 2,
    ),
}

_missing_defaults = [
    instrument_id
    for instrument_id in sources.DEFAULT_MARKET_INSTRUMENTS
    if instrument_id not in INSTRUMENTS
]
if _missing_defaults:
    raise RuntimeError(
        "market catalog is missing default instruments: "
        + ", ".join(_missing_defaults)
    )


@dataclass(frozen=True)
class Observation:
    instrument_id: str
    label: str
    asset_class: str
    region: str
    unit: str
    value: str
    previous_value: str
    change: str
    change_percent: str
    comparison_period: str
    observed_at: str
    retrieved_at: str
    source_name: str
    source_url: str
    market_status: str
    delayed: bool
    stale: bool
    delay_label: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CollectionResult:
    observations: tuple[Observation, ...]
    unavailable: tuple[dict[str, Any], ...]
    notes: tuple[str, ...]


# ---- parsing helpers ---------------------------------------------------------


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _quantized(value: Decimal, decimals: int) -> Decimal:
    quantum = Decimal(1).scaleb(-decimals)
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _fixed(value: Decimal, decimals: int) -> str:
    return f"{_quantized(value, decimals):.{decimals}f}"


def _signed(value: Decimal, decimals: int) -> str:
    return f"{_quantized(value, decimals):+.{decimals}f}"


def _delay_fields(observed_date: date, now: datetime) -> tuple[bool, bool, str]:
    now_date = _utc(now).date()
    age_days = (now_date - observed_date).days
    delayed = observed_date < now_date
    stale = age_days > STALE_AFTER_DAYS
    if stale:
        delay_label = (
            f"stale — {age_days} days old "
            f"(older than {STALE_AFTER_DAYS}-day threshold)"
        )
    elif delayed:
        unit = "day" if age_days == 1 else "days"
        delay_label = (
            f"delayed — {age_days} {unit} old relative to {now_date.isoformat()}"
        )
    else:
        delay_label = (
            f"same-day observation relative to {now_date.isoformat()}"
        )
    return delayed, stale, delay_label


def _build_observation(
    instrument: Instrument,
    *,
    latest_date: date,
    latest_value: Decimal,
    previous_date: date | None,
    previous_value: Decimal | None,
    now: datetime,
    source_name: str,
    source_url: str,
    market_status: str,
    comparison_label: str = "vs previous observation",
) -> Observation:
    previous_text = ""
    change_text = ""
    change_percent_text = ""
    if previous_value is not None and previous_date is not None:
        previous_text = _fixed(previous_value, instrument.decimals)
        change = latest_value - previous_value
        signed_change = _signed(change, instrument.decimals)
        if instrument.asset_class == "rates":
            change_text = f"{signed_change} pp"
        else:
            change_text = signed_change
            if previous_value != 0:
                percent = (change / previous_value) * Decimal(100)
                change_percent_text = f"{_signed(percent, 2)}%"
        comparison_period = f"{comparison_label} ({previous_date.isoformat()})"
    else:
        comparison_period = "no previous observation available"

    delayed, stale, delay_label = _delay_fields(latest_date, now)
    return Observation(
        instrument_id=instrument.id,
        label=instrument.label,
        asset_class=instrument.asset_class,
        region=instrument.region,
        unit=instrument.unit,
        value=_fixed(latest_value, instrument.decimals),
        previous_value=previous_text,
        change=change_text,
        change_percent=change_percent_text,
        comparison_period=comparison_period,
        observed_at=latest_date.isoformat(),
        retrieved_at=_utc(now).isoformat(timespec="seconds"),
        source_name=source_name,
        source_url=source_url,
        market_status=market_status,
        delayed=delayed,
        stale=stale,
        delay_label=delay_label,
    )


def _unique_ids(instrument_ids: list[str]) -> list[str]:
    return list(dict.fromkeys(instrument_ids))


# ---- pure parsers ------------------------------------------------------------


def parse_ecb_history(
    xml_text: str,
    instrument_ids: list[str],
    *,
    now: datetime,
) -> list[Observation]:
    """Parse ECB eurofxref history XML; latest and previous available rates."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    history: dict[str, dict[date, Decimal]] = {}
    for element in root.iter():
        if not str(element.tag).endswith("Cube"):
            continue
        time_attr = element.attrib.get("time")
        if not time_attr:
            continue
        try:
            observed_date = date.fromisoformat(time_attr.strip())
        except ValueError:
            continue
        for child in list(element):
            if not str(child.tag).endswith("Cube"):
                continue
            currency = (child.attrib.get("currency") or "").strip().upper()
            rate_raw = (child.attrib.get("rate") or "").strip()
            if not currency or not rate_raw:
                continue
            try:
                rate = Decimal(rate_raw)
            except InvalidOperation:
                continue
            history.setdefault(currency, {})[observed_date] = rate

    observations: list[Observation] = []
    for instrument_id in _unique_ids(list(instrument_ids or [])):
        instrument = INSTRUMENTS.get(instrument_id)
        if instrument is None or instrument.provider != "ecb":
            continue
        points = sorted(history.get(instrument.provider_ref.upper(), {}).items())
        if not points:
            continue
        latest_date, latest_value = points[-1]
        previous_date, previous_value = (
            points[-2] if len(points) >= 2 else (None, None)
        )
        observations.append(
            _build_observation(
                instrument,
                latest_date=latest_date,
                latest_value=latest_value,
                previous_date=previous_date,
                previous_value=previous_value,
                now=now,
                source_name=ECB_SOURCE_NAME,
                source_url=ECB_HIST_URL,
                market_status=ECB_MARKET_STATUS,
                comparison_label="vs previous reference rate",
            )
        )
    return observations


def _parse_rows(
    csv_text: str,
    instrument: Instrument,
    *,
    value_column: str,
    now: datetime,
    source_name: str,
    source_url: str,
    market_status: str,
) -> Observation | None:
    if not isinstance(csv_text, str) or not csv_text.strip():
        return None
    try:
        rows = list(csv.reader(io.StringIO(csv_text)))
    except csv.Error:
        return None
    points: dict[date, Decimal] = {}
    for row in rows:
        if len(row) < 2:
            continue
        date_raw = (row[0] or "").strip()
        if not date_raw:
            continue
        try:
            observed_date = date.fromisoformat(date_raw)
        except ValueError:
            continue  # header or malformed row
        if value_column == "close":
            if len(row) < 5:
                continue
            value_raw = (row[4] or "").strip()
        else:
            value_raw = (row[1] or "").strip()
        if value_raw in ("", ".", "NA", "NaN", "nan"):
            continue
        try:
            value = Decimal(value_raw)
        except InvalidOperation:
            continue
        points[observed_date] = value
    if not points:
        return None
    ordered = sorted(points.items())
    latest_date, latest_value = ordered[-1]
    previous_date, previous_value = (
        ordered[-2] if len(ordered) >= 2 else (None, None)
    )
    return _build_observation(
        instrument,
        latest_date=latest_date,
        latest_value=latest_value,
        previous_date=previous_date,
        previous_value=previous_value,
        now=now,
        source_name=source_name,
        source_url=source_url,
        market_status=market_status,
    )


def parse_fred_csv(
    csv_text: str,
    instrument: Instrument,
    *,
    now: datetime,
) -> Observation | None:
    """Parse a FRED CSV series; skip missing '.' rows and take the last two."""
    return _parse_rows(
        csv_text,
        instrument,
        value_column="second",
        now=now,
        source_name=FRED_SOURCE_NAME,
        source_url=f"https://fred.stlouisfed.org/series/{instrument.provider_ref}",
        market_status=FRED_MARKET_STATUS,
    )


def parse_stooq_csv(
    csv_text: str,
    instrument: Instrument,
    *,
    now: datetime,
) -> Observation | None:
    """Parse a Stooq daily CSV; latest/previous Close values."""
    return _parse_rows(
        csv_text,
        instrument,
        value_column="close",
        now=now,
        source_name=STOOQ_SOURCE_NAME,
        source_url=f"https://stooq.com/q/?s={instrument.provider_ref}",
        market_status=STOOQ_MARKET_STATUS,
    )


# ---- collection --------------------------------------------------------------


def _unavailable_entry(instrument_id: str, reason: str) -> dict[str, str]:
    instrument = INSTRUMENTS.get(instrument_id)
    return {
        "instrument_id": instrument_id,
        "label": instrument.label if instrument else instrument_id,
        "reason": reason,
    }


async def collect_observations(
    client: Any,
    instrument_ids: list[str],
    *,
    now: datetime | None = None,
) -> CollectionResult:
    """Collect observations from ECB/FRED/Stooq, disclosing every failure."""
    current = _utc(now) if now is not None else datetime.now(UTC)
    requested_input = list(instrument_ids or list(sources.DEFAULT_MARKET_INSTRUMENTS))
    if not requested_input:
        requested_input = list(sources.DEFAULT_MARKET_INSTRUMENTS)
    requested = _unique_ids(requested_input)

    polite = PolitenessLayer(min_gap=REQUEST_MIN_GAP_SECONDS)
    observations_by_id: dict[str, Observation] = {}
    unavailable_by_id: dict[str, dict[str, str]] = {}
    notes: list[str] = []

    ecb_ids: list[str] = []
    fred_ids: list[str] = []
    stooq_ids: list[str] = []

    for instrument_id in requested:
        instrument = INSTRUMENTS.get(instrument_id)
        if instrument is None:
            unavailable_by_id[instrument_id] = _unavailable_entry(
                instrument_id, "unknown instrument"
            )
        elif instrument.provider == "ecb":
            ecb_ids.append(instrument_id)
        elif instrument.provider == "fred":
            fred_ids.append(instrument_id)
        elif instrument.provider == "stooq":
            stooq_ids.append(instrument_id)
        else:
            unavailable_by_id[instrument_id] = _unavailable_entry(
                instrument_id, f"unsupported provider: {instrument.provider}"
            )

    async def fetch(url: str) -> Any:
        return await polite.request(client, url)

    if ecb_ids:
        try:
            response = await fetch(ECB_HIST_URL)
            if not 200 <= response.status_code < 300:
                reason = f"HTTP {response.status_code}"
                notes.append(f"ECB request failed: {reason}")
                for instrument_id in ecb_ids:
                    unavailable_by_id[instrument_id] = _unavailable_entry(
                        instrument_id, reason
                    )
            else:
                parsed = parse_ecb_history(response.text, ecb_ids, now=current)
                for observation in parsed:
                    observations_by_id[observation.instrument_id] = observation
                for instrument_id in ecb_ids:
                    if instrument_id not in observations_by_id:
                        reason = "no observation available in ECB response"
                        unavailable_by_id[instrument_id] = _unavailable_entry(
                            instrument_id, reason
                        )
                        notes.append(f"ECB {instrument_id}: {reason}")
        except Exception as exc:  # provider failure is disclosed, never raised
            reason = f"request failed: {type(exc).__name__}"
            notes.append(f"ECB request failed: {exc}")
            for instrument_id in ecb_ids:
                if instrument_id not in observations_by_id:
                    unavailable_by_id[instrument_id] = _unavailable_entry(
                        instrument_id, reason
                    )

    for instrument_id in fred_ids:
        instrument = INSTRUMENTS[instrument_id]
        url = FRED_CSV_URL_TEMPLATE.format(series=instrument.provider_ref)
        try:
            response = await fetch(url)
            if not 200 <= response.status_code < 300:
                reason = f"HTTP {response.status_code}"
                notes.append(f"FRED {instrument.provider_ref}: {reason}")
                unavailable_by_id[instrument_id] = _unavailable_entry(
                    instrument_id, reason
                )
                continue
            observation = parse_fred_csv(response.text, instrument, now=current)
            if observation is None:
                reason = "no usable observation in FRED response"
                notes.append(f"FRED {instrument.provider_ref}: {reason}")
                unavailable_by_id[instrument_id] = _unavailable_entry(
                    instrument_id, reason
                )
            else:
                observations_by_id[instrument_id] = observation
        except Exception as exc:
            reason = f"request or parse failed: {type(exc).__name__}"
            notes.append(f"FRED {instrument.provider_ref}: {exc}")
            unavailable_by_id[instrument_id] = _unavailable_entry(
                instrument_id, reason
            )

    for instrument_id in stooq_ids:
        instrument = INSTRUMENTS[instrument_id]
        url = STOOQ_CSV_URL_TEMPLATE.format(symbol=instrument.provider_ref)
        try:
            response = await fetch(url)
            if not 200 <= response.status_code < 300:
                reason = f"HTTP {response.status_code}"
                notes.append(f"Stooq {instrument.provider_ref}: {reason}")
                unavailable_by_id[instrument_id] = _unavailable_entry(
                    instrument_id, reason
                )
                continue
            observation = parse_stooq_csv(response.text, instrument, now=current)
            if observation is None:
                reason = "no usable observation in Stooq response"
                notes.append(f"Stooq {instrument.provider_ref}: {reason}")
                unavailable_by_id[instrument_id] = _unavailable_entry(
                    instrument_id, reason
                )
            else:
                observations_by_id[instrument_id] = observation
        except Exception as exc:
            reason = f"request or parse failed: {type(exc).__name__}"
            notes.append(f"Stooq {instrument.provider_ref}: {exc}")
            unavailable_by_id[instrument_id] = _unavailable_entry(
                instrument_id, reason
            )

    observations = tuple(
        observations_by_id[instrument_id]
        for instrument_id in requested
        if instrument_id in observations_by_id
    )
    unavailable = tuple(
        unavailable_by_id[instrument_id]
        for instrument_id in requested
        if instrument_id in unavailable_by_id
    )
    return CollectionResult(
        observations=observations,
        unavailable=unavailable,
        notes=tuple(notes),
    )


# ---- selection and derived extras -------------------------------------------


def _change_decimal(raw: str) -> Decimal | None:
    if not raw:
        return None
    cleaned = str(raw).strip()
    for suffix in ("pp", "bp", "points", "point", "%", "pct"):
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
            break
    cleaned = cleaned.replace(",", "").replace("+", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _is_significant(observation: Observation) -> bool:
    if observation.asset_class == "rates":
        change = _change_decimal(observation.change)
        return change is not None and abs(change) >= Decimal("0.05")
    percent = _change_decimal(observation.change_percent)
    return percent is not None and abs(percent) >= Decimal("1.0")


def select_observations(
    observations: list[Observation] | tuple[Observation, ...],
    instrument_ids: list[str],
    comprehensiveness: str,
) -> tuple[list[Observation], list[str]]:
    """Select observations for a comprehensiveness level plus disclosure notes."""
    observed_list = list(observations or [])
    configured = _unique_ids(
        list(instrument_ids or [o.instrument_id for o in observed_list])
    )
    order = {instrument_id: index for index, instrument_id in enumerate(configured)}
    configured_set = set(configured)
    observed = sorted(
        (o for o in observed_list if o.instrument_id in configured_set),
        key=lambda o: order.get(o.instrument_id, len(order)),
    )

    if comprehensiveness in ("standard", "detailed"):
        return observed, []

    # Concise: primary configured instrument per asset class plus significant
    # moves, capped at 8, with a count/omission disclosure for filtered rows.
    by_id = {o.instrument_id: o for o in observed}
    primaries: list[Observation] = []
    seen_classes: set[str] = set()
    for instrument_id in configured:
        observation = by_id.get(instrument_id)
        if observation is None:
            continue
        if observation.asset_class not in seen_classes:
            primaries.append(observation)
            seen_classes.add(observation.asset_class)

    primary_ids = {o.instrument_id for o in primaries}
    significant = [
        by_id[instrument_id]
        for instrument_id in configured
        if instrument_id in by_id
        and instrument_id not in primary_ids
        and _is_significant(by_id[instrument_id])
    ]
    selected = (primaries + significant)[:8]
    selected.sort(key=lambda o: order.get(o.instrument_id, len(order)))
    selected_ids = {o.instrument_id for o in selected}
    omitted = [o for o in observed if o.instrument_id not in selected_ids]
    notes: list[str] = []
    if omitted:
        notes.append(
            f"Concise selection: kept {len(selected)} of {len(observed)} "
            f"observed configured instruments; omitted {len(omitted)} "
            f"({', '.join(o.instrument_id for o in omitted)})."
        )
    return selected, notes


def derived_extras(observations: list[Observation] | tuple[Observation, ...]) -> list[str]:
    """Deterministic derived lines when both legs of a spread are available."""
    by_id = {o.instrument_id: o for o in (observations or [])}
    extras: list[str] = []
    if "us_10y" in by_id and "us_2y" in by_id:
        try:
            ten = Decimal(by_id["us_10y"].value.replace(",", ""))
            two = Decimal(by_id["us_2y"].value.replace(",", ""))
            spread = ten - two
            extras.append(f"10Y–2Y spread: {_signed(spread, 2)} pp")
        except (InvalidOperation, ValueError, AttributeError):
            pass
    if "brent" in by_id and "wti" in by_id:
        try:
            brent = Decimal(by_id["brent"].value.replace(",", ""))
            wti = Decimal(by_id["wti"].value.replace(",", ""))
            spread = brent - wti
            extras.append(f"Brent–WTI spread: {_signed(spread, 2)} USD/bbl")
        except (InvalidOperation, ValueError, AttributeError):
            pass
    return extras
