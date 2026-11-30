"""TravClan Weather-Cancellation Analyzer.

Investigates whether historical weather conditions on hotel check-in dates
(from the Open-Meteo Historical Weather API) are associated with higher
cancellation or no-show rates for Goa and Manali bookings in 2024.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/era5"
DEFAULT_TIMEZONE = "Asia/Kolkata"
REQUEST_TIMEOUT_SECONDS = 20
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 0.5
DEFAULT_CACHE_TTL_SECONDS = 3600
TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
MIN_RECOMMENDED_SAMPLE_SIZE = 30

WEATHER_COLUMNS = [
    "property_city",
    "weather_date",
    "precipitation_sum",
    "temperature_2m_max",
]

# City coordinates documented for the assessment
CITY_COORDINATES: dict[str, dict[str, float]] = {
    "Goa": {"latitude": 15.2993, "longitude": 74.1240},
    "Manali": {"latitude": 32.2432, "longitude": 77.1892},
}

# Analyst-defined weather thresholds (not official meteorological warnings)
HEAVY_RAIN_MM = 20.0
EXTREME_HEAT_C = 35.0
EXTREME_COLD_C = 5.0

# Thread-safe in-memory TTL cache for weather API responses
_WEATHER_CACHE_LOCK = threading.Lock()
_WEATHER_CACHE: dict[tuple[str, float, float, str, str], tuple[float, pd.DataFrame]] = {}


def _empty_weather_df() -> pd.DataFrame:
    return pd.DataFrame(columns=WEATHER_COLUMNS)


def clear_weather_cache() -> None:
    """Clear the in-memory weather API cache."""
    with _WEATHER_CACHE_LOCK:
        _WEATHER_CACHE.clear()


def get_weather_cache_info() -> dict[str, Any]:
    """Return metadata about currently cached weather entries."""
    now = time.monotonic()
    with _WEATHER_CACHE_LOCK:
        entries = [
            {
                "city": key[0],
                "start_date": key[3],
                "end_date": key[4],
                "age_seconds": round(now - ts, 1),
                "rows": len(df),
            }
            for key, (ts, df) in _WEATHER_CACHE.items()
        ]
    return {"cached_entries": len(entries), "entries": entries}


def load_and_clean_bookings(
    csv_path: str | Path,
    target_cities: tuple[str, ...] = ("Goa", "Manali"),
    target_year: int = 2024,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load hotel bookings CSV, apply data-quality rules, and filter to scope."""
    # keep_default_na=False preserves literal 'None' in customer_loyalty_tier
    raw_df = pd.read_csv(csv_path, keep_default_na=False)
    total_raw = len(raw_df)

    date_cols = [
        "customer_signup_date",
        "booking_date",
        "checkin_date",
        "checkout_date",
    ]
    for col in date_cols:
        raw_df[col] = pd.to_datetime(raw_df[col], errors="coerce")

    raw_df["num_rooms"] = pd.to_numeric(raw_df["num_rooms"], errors="coerce")
    raw_df["total_amount"] = pd.to_numeric(raw_df["total_amount"], errors="coerce")

    invalid_stay = raw_df["checkout_date"] <= raw_df["checkin_date"]
    invalid_signup = raw_df["booking_date"] < raw_df["customer_signup_date"]
    invalid_rooms = raw_df["num_rooms"].isna() | (raw_df["num_rooms"] <= 0)
    invalid_dates = raw_df[date_cols].isna().any(axis=1)

    excluded_mask = invalid_stay | invalid_signup | invalid_rooms | invalid_dates
    clean_df = raw_df.loc[~excluded_mask].copy()

    # Do not count Cancelled or No-Show bookings as realized revenue
    clean_df["realized_revenue"] = clean_df["total_amount"].where(
        clean_df["booking_status"] == "Completed", 0.0
    )

    scope_mask = clean_df["property_city"].isin(target_cities) & (
        clean_df["checkin_date"].dt.year == target_year
    )
    scoped_df = clean_df.loc[scope_mask].copy()
    scoped_df["checkin_date"] = scoped_df["checkin_date"].dt.normalize()

    raw_scope_count = int(
        (
            raw_df["property_city"].isin(target_cities)
            & (raw_df["checkin_date"].dt.year == target_year)
        ).sum()
    )

    stats = {
        "raw_total": total_raw,
        "excluded_invalid_stay": int(invalid_stay.sum()),
        "excluded_before_signup": int(invalid_signup.sum()),
        "excluded_zero_or_invalid_rooms": int(invalid_rooms.sum()),
        "excluded_invalid_dates": int(invalid_dates.sum()),
        "total_excluded": int(excluded_mask.sum()),
        "clean_total": len(clean_df),
        "raw_scope_count": raw_scope_count,
        "clean_scope_count": len(scoped_df),
        "loyalty_none_count": int((scoped_df["customer_loyalty_tier"] == "None").sum()),
    }
    return scoped_df, stats


def _validate_weather_payload(payload: Any, city: str) -> tuple[pd.DataFrame, str | None]:
    """Validate Open-Meteo JSON payload and convert to a clean DataFrame."""
    if not isinstance(payload, dict):
        return _empty_weather_df(), "failed: malformed JSON root"

    daily = payload.get("daily")
    if not isinstance(daily, dict) or "time" not in daily:
        return _empty_weather_df(), "failed: missing daily.time"

    times = daily.get("time")
    precip = daily.get("precipitation_sum")
    temp_max = daily.get("temperature_2m_max")

    if not (isinstance(times, list) and isinstance(precip, list) and isinstance(temp_max, list)):
        return _empty_weather_df(), "failed: malformed daily arrays"

    if len(times) == 0:
        return _empty_weather_df(), "failed: empty weather response"

    if not (len(times) == len(precip) == len(temp_max)):
        return _empty_weather_df(), "failed: mismatched daily array lengths"

    weather_df = pd.DataFrame(
        {
            "property_city": city,
            "weather_date": pd.to_datetime(times, errors="coerce").normalize(),
            "precipitation_sum": pd.to_numeric(precip, errors="coerce"),
            "temperature_2m_max": pd.to_numeric(temp_max, errors="coerce"),
        }
    )
    weather_df = weather_df.dropna(subset=["weather_date"]).reset_index(drop=True)
    if weather_df.empty:
        return _empty_weather_df(), "failed: no valid weather dates"

    return weather_df, None


def fetch_city_weather(
    city: str,
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    session: requests.Session | None = None,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    use_cache: bool = True,
    force_refresh: bool = False,
    cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    status_out: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Fetch daily historical weather for one city from Open-Meteo Archive API."""
    cache_key = (city, float(latitude), float(longitude), start_date, end_date)
    if use_cache and not force_refresh and session is None:
        with _WEATHER_CACHE_LOCK:
            cached = _WEATHER_CACHE.get(cache_key)
            if cached is not None:
                ts, cached_df = cached
                if (time.monotonic() - ts) < cache_ttl_seconds:
                    if status_out is not None:
                        status_out["status"] = f"cached ({len(cached_df)} days)"
                    logger.info("Using cached weather for %s (%d days).", city, len(cached_df))
                    return cached_df.copy()

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date,
        "end_date": end_date,
        "daily": "precipitation_sum,temperature_2m_max",
        "timezone": DEFAULT_TIMEZONE,
    }
    client = session or requests
    headers = {"User-Agent": "TravClan-WeatherAnalyzer/1.0"}
    attempts = max(1, max_retries)
    last_error = "failed"

    for attempt in range(1, attempts + 1):
        try:
            response = client.get(
                OPEN_METEO_ARCHIVE_URL, params=params, headers=headers, timeout=timeout
            )
            response.raise_for_status()
            payload = response.json()
        except requests.exceptions.Timeout:
            last_error = "failed: timeout"
            logger.error(
                "Timeout fetching weather for %s (%s to %s, attempt %d/%d).",
                city,
                start_date,
                end_date,
                attempt,
                attempts,
            )
        except requests.exceptions.HTTPError as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            last_error = f"failed: HTTP {status_code}" if status_code else "failed: HTTP error"
            logger.error("HTTP error fetching weather for %s: %s", city, exc)
            if status_code is not None and status_code not in TRANSIENT_STATUS_CODES:
                break
        except requests.exceptions.RequestException as exc:
            last_error = "failed: network error"
            logger.error("Request error fetching weather for %s: %s", city, exc)
        except ValueError as exc:
            last_error = "failed: invalid JSON"
            logger.error("Invalid JSON response for %s: %s", city, exc)
            break
        else:
            weather_df, validation_err = _validate_weather_payload(payload, city)
            if validation_err is not None:
                logger.error("%s for %s.", validation_err, city)
                if status_out is not None:
                    status_out["status"] = validation_err
                return _empty_weather_df()

            if use_cache and session is None:
                with _WEATHER_CACHE_LOCK:
                    _WEATHER_CACHE[cache_key] = (time.monotonic(), weather_df.copy())

            if status_out is not None:
                status_out["status"] = f"success ({len(weather_df)} days)"
            logger.info("Successfully fetched %d weather days for %s.", len(weather_df), city)
            return weather_df

        if attempt < attempts and backoff_seconds > 0:
            time.sleep(backoff_seconds * (2 ** (attempt - 1)))

    if status_out is not None:
        status_out["status"] = last_error
    return _empty_weather_df()


def fetch_weather_for_bookings(
    bookings_df: pd.DataFrame,
    city_coords: dict[str, dict[str, float]] = CITY_COORDINATES,
    session: requests.Session | None = None,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    use_cache: bool = True,
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Group bookings by city and fetch one date-range weather request per city."""
    weather_frames: list[pd.DataFrame] = []
    fetch_status: dict[str, str] = {}

    for city, group in bookings_df.groupby("property_city"):
        coords = city_coords.get(city)
        if not coords:
            logger.warning("No coordinates configured for city: %s", city)
            fetch_status[city] = "failed: missing coordinates"
            continue

        start_date = group["checkin_date"].min().strftime("%Y-%m-%d")
        end_date = group["checkin_date"].max().strftime("%Y-%m-%d")

        status_holder: dict[str, str] = {}
        city_weather = fetch_city_weather(
            city=city,
            latitude=coords["latitude"],
            longitude=coords["longitude"],
            start_date=start_date,
            end_date=end_date,
            session=session,
            timeout=timeout,
            use_cache=use_cache,
            force_refresh=force_refresh,
            status_out=status_holder,
        )
        if city_weather.empty:
            fetch_status[city] = status_holder.get("status", "failed")
        else:
            fetch_status[city] = status_holder.get("status", f"success ({len(city_weather)} days)")
            weather_frames.append(city_weather)

    if not weather_frames:
        return _empty_weather_df(), fetch_status

    combined = pd.concat(weather_frames, ignore_index=True)
    return combined, fetch_status


def merge_bookings_with_weather(
    bookings_df: pd.DataFrame,
    weather_df: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Left-join weather onto bookings by (property_city, checkin_date == weather_date)."""
    rows_before = len(bookings_df)
    duplicate_weather_rows = 0

    if not weather_df.empty:
        duplicate_weather_rows = int(
            weather_df.duplicated(subset=["property_city", "weather_date"]).sum()
        )
        dedup_weather = weather_df.drop_duplicates(
            subset=["property_city", "weather_date"], keep="first"
        ).copy()
    else:
        dedup_weather = _empty_weather_df()

    merged = bookings_df.merge(
        dedup_weather,
        how="left",
        left_on=["property_city", "checkin_date"],
        right_on=["property_city", "weather_date"],
    )

    rows_after = len(merged)
    has_weather = merged["precipitation_sum"].notna() & merged["temperature_2m_max"].notna()

    validation = {
        "rows_before_merge": rows_before,
        "rows_after_merge": rows_after,
        "row_count_preserved": rows_before == rows_after,
        "duplicate_weather_records_found": duplicate_weather_rows,
        "bookings_with_weather": int(has_weather.sum()),
        "bookings_missing_weather": int((~has_weather).sum()),
    }
    return merged, validation


def classify_weather(
    df: pd.DataFrame,
    rain_mm: float = HEAVY_RAIN_MM,
    heat_c: float = EXTREME_HEAT_C,
    cold_c: float = EXTREME_COLD_C,
) -> pd.DataFrame:
    """Add rain, temperature, and combined weather category columns."""
    out = df.copy()
    has_weather = out["precipitation_sum"].notna() & out["temperature_2m_max"].notna()

    rain_label_heavy = f"Heavy Rain (>={rain_mm:.0f}mm)"
    rain_label_non_heavy = f"Non-Heavy Rain (<{rain_mm:.0f}mm)"
    temp_label_heat = f"Extreme Heat (>={heat_c:.0f}C)"
    temp_label_cold = f"Extreme Cold (<={cold_c:.0f}C)"
    temp_label_normal = f"Normal Temp ({cold_c:.0f}-{heat_c:.0f}C)"

    out["rain_category"] = "Missing Weather"
    out.loc[has_weather & (out["precipitation_sum"] >= rain_mm), "rain_category"] = rain_label_heavy
    out.loc[has_weather & (out["precipitation_sum"] < rain_mm), "rain_category"] = rain_label_non_heavy

    out["temp_category"] = "Missing Weather"
    out.loc[has_weather & (out["temperature_2m_max"] >= heat_c), "temp_category"] = temp_label_heat
    out.loc[has_weather & (out["temperature_2m_max"] <= cold_c), "temp_category"] = temp_label_cold
    out.loc[
        has_weather & (out["temperature_2m_max"] > cold_c) & (out["temperature_2m_max"] < heat_c),
        "temp_category",
    ] = temp_label_normal

    out["weather_category"] = "Missing Weather"
    out.loc[has_weather, "weather_category"] = "Normal"
    out.loc[has_weather & (out["temperature_2m_max"] <= cold_c), "weather_category"] = "Extreme Cold"
    out.loc[has_weather & (out["temperature_2m_max"] >= heat_c), "weather_category"] = "Extreme Heat"
    # Heavy rain takes precedence in combined classification
    out.loc[has_weather & (out["precipitation_sum"] >= rain_mm), "weather_category"] = "Heavy Rain"

    return out


def filter_bookings(
    df: pd.DataFrame,
    city: str | None = None,
    segment: str | None = None,
    channel: str | None = None,
    weather_category: str | None = None,
    rain_category: str | None = None,
    search: str | None = None,
) -> pd.DataFrame:
    """Apply interactive dimension and search filters to enriched bookings."""
    filtered = df
    if city and city != "All Cities":
        filtered = filtered[filtered["property_city"] == city]
    if segment and segment != "All Segments":
        filtered = filtered[filtered["customer_segment"] == segment]
    if channel and channel != "All Channels":
        filtered = filtered[filtered["booking_channel"] == channel]
    if weather_category and weather_category != "All":
        filtered = filtered[filtered["weather_category"] == weather_category]
    if rain_category and rain_category != "All":
        filtered = filtered[filtered["rain_category"] == rain_category]
    if search and search.strip():
        q = search.strip().lower()
        search_cols = [
            col
            for col in (
                "booking_id",
                "customer_name",
                "property_name",
                "property_city",
                "customer_segment",
                "booking_channel",
                "booking_status",
            )
            if col in filtered.columns
        ]
        if search_cols:
            mask = pd.Series(False, index=filtered.index)
            for col in search_cols:
                mask = mask | filtered[col].astype(str).str.lower().str.contains(q, regex=False)
            filtered = filtered[mask]
    return filtered.copy()


def _aggregate_counts(sub: pd.DataFrame) -> dict[str, Any]:
    total = len(sub)
    cancelled = int((sub["booking_status"] == "Cancelled").sum())
    no_show = int((sub["booking_status"] == "No-Show").sum())
    completed = int((sub["booking_status"] == "Completed").sum())
    cancel_rate = round(cancelled / total * 100, 2) if total > 0 else 0.0
    no_show_rate = round(no_show / total * 100, 2) if total > 0 else 0.0
    return {
        "total_bookings": total,
        "completed_bookings": completed,
        "cancelled_bookings": cancelled,
        "no_show_bookings": no_show,
        "cancellation_rate_pct": cancel_rate,
        "no_show_rate_pct": no_show_rate,
    }


def compute_rate_metrics(df: pd.DataFrame, group_cols: list[str] | None = None) -> pd.DataFrame:
    """Compute total bookings, cancelled/no-show counts, and percentage rates."""
    if df.empty:
        cols = (group_cols or []) + [
            "total_bookings",
            "completed_bookings",
            "cancelled_bookings",
            "no_show_bookings",
            "cancellation_rate_pct",
            "no_show_rate_pct",
        ]
        return pd.DataFrame(columns=cols)

    if group_cols:
        grouped = df.groupby(group_cols, dropna=False)
        rows = []
        for keys, sub in grouped:
            key_tuple = keys if isinstance(keys, tuple) else (keys,)
            row = dict(zip(group_cols, key_tuple))
            row.update(_aggregate_counts(sub))
            rows.append(row)
        return pd.DataFrame(rows)

    return pd.DataFrame([_aggregate_counts(df)])


def compute_rain_comparison(
    df: pd.DataFrame,
    rain_mm: float = HEAVY_RAIN_MM,
) -> dict[str, Any]:
    """Compare heavy-rain vs non-heavy-rain cancellation metrics for weather-matched rows."""
    valid_w = df[df["precipitation_sum"].notna() & df["temperature_2m_max"].notna()]
    if valid_w.empty:
        return {
            "weather_available": False,
            "bookings_with_weather": 0,
            "distinct_weather_dates": 0,
            "heavy_rain": _aggregate_counts(valid_w),
            "non_heavy_rain": _aggregate_counts(valid_w),
            "heavy_rain_dates": 0,
            "non_heavy_rain_dates": 0,
            "percentage_point_diff": None,
        }

    heavy = valid_w[valid_w["precipitation_sum"] >= rain_mm]
    non_heavy = valid_w[valid_w["precipitation_sum"] < rain_mm]
    heavy_stats = _aggregate_counts(heavy)
    non_heavy_stats = _aggregate_counts(non_heavy)

    diff_pp: float | None = None
    if heavy_stats["total_bookings"] > 0 and non_heavy_stats["total_bookings"] > 0:
        diff_pp = round(
            heavy_stats["cancellation_rate_pct"] - non_heavy_stats["cancellation_rate_pct"], 2
        )

    distinct_dates = int(valid_w["checkin_date"].nunique()) if "checkin_date" in valid_w else 0
    heavy_dates = int(heavy["checkin_date"].nunique()) if "checkin_date" in heavy else 0
    non_heavy_dates = int(non_heavy["checkin_date"].nunique()) if "checkin_date" in non_heavy else 0

    return {
        "weather_available": True,
        "bookings_with_weather": len(valid_w),
        "distinct_weather_dates": distinct_dates,
        "heavy_rain": heavy_stats,
        "non_heavy_rain": non_heavy_stats,
        "heavy_rain_dates": heavy_dates,
        "non_heavy_rain_dates": non_heavy_dates,
        "percentage_point_diff": diff_pp,
    }


def compute_overview_metrics(
    df: pd.DataFrame,
    rain_mm: float = HEAVY_RAIN_MM,
) -> dict[str, Any]:
    """Compute top-level KPI metrics for the filtered booking selection."""
    counts = _aggregate_counts(df)
    total = counts["total_bookings"]
    has_weather = df["precipitation_sum"].notna() & df["temperature_2m_max"].notna()
    with_weather = int(has_weather.sum())
    missing_weather = total - with_weather
    coverage_pct = round(with_weather / total * 100, 2) if total > 0 else 0.0
    realized_revenue = round(float(df["realized_revenue"].sum()), 2) if total > 0 else 0.0
    rain_comp = compute_rain_comparison(df, rain_mm=rain_mm)

    return {
        **counts,
        "realized_revenue": realized_revenue,
        "bookings_with_weather": with_weather,
        "bookings_missing_weather": missing_weather,
        "weather_coverage_pct": coverage_pct,
        "distinct_weather_dates": rain_comp["distinct_weather_dates"],
        "rain_comparison": rain_comp,
    }


def compute_city_comparison(
    df: pd.DataFrame,
    rain_mm: float = HEAVY_RAIN_MM,
) -> dict[str, Any]:
    """Compute city-by-city overall, rain, temperature, and combined weather comparisons."""
    cities_out: list[dict[str, Any]] = []
    for city in sorted(df["property_city"].unique()):
        city_df = df[df["property_city"] == city]
        overall = _aggregate_counts(city_df)
        rain_comp = compute_rain_comparison(city_df, rain_mm=rain_mm)

        valid_w = city_df[city_df["weather_category"] != "Missing Weather"]
        temp_rows = (
            compute_rate_metrics(valid_w, ["temp_category"]).to_dict(orient="records")
            if not valid_w.empty
            else []
        )
        weather_rows = (
            compute_rate_metrics(valid_w, ["weather_category"]).to_dict(orient="records")
            if not valid_w.empty
            else []
        )

        cities_out.append(
            {
                "city": city,
                "overall": overall,
                "realized_revenue": round(float(city_df["realized_revenue"].sum()), 2),
                "rain_comparison": rain_comp,
                "temperature_breakdown": temp_rows,
                "weather_breakdown": weather_rows,
            }
        )

    return {"cities": cities_out}


def compute_dynamic_insights(
    df: pd.DataFrame,
    rain_mm: float = HEAVY_RAIN_MM,
    heat_c: float = EXTREME_HEAT_C,
    cold_c: float = EXTREME_COLD_C,
    min_sample_size: int = MIN_RECOMMENDED_SAMPLE_SIZE,
) -> dict[str, Any]:
    """Generate dynamic, data-backed business insights with sample-size warnings."""
    methodology_note = (
        "Observational analysis only: weather conditions on check-in dates are associated with "
        "cancellation differences, but do not prove causation. Seasonality, pricing, and property "
        "mix may also contribute."
    )

    if df.empty:
        return {
            "weather_available": False,
            "headline": "No bookings match the current filters.",
            "summary_text": "No booking records match the selected filters. Adjust filters to view insights.",
            "city_insights": [],
            "temperature_insights": [],
            "business_implications": [],
            "sample_size_warnings": ["Current selection contains 0 bookings."],
            "methodology_note": methodology_note,
        }

    overall = _aggregate_counts(df)
    rain_comp = compute_rain_comparison(df, rain_mm=rain_mm)
    valid_w = df[df["weather_category"] != "Missing Weather"]

    if not rain_comp["weather_available"]:
        return {
            "weather_available": False,
            "headline": "Weather data unavailable for current selection.",
            "summary_text": (
                f"Across {overall['total_bookings']:,} bookings, overall cancellation rate is "
                f"{overall['cancellation_rate_pct']:.2f}% ({overall['cancelled_bookings']}/{overall['total_bookings']}) "
                f"and no-show rate is {overall['no_show_rate_pct']:.2f}% "
                f"({overall['no_show_bookings']}/{overall['total_bookings']}). "
                "Historical weather data is currently unavailable, so weather-impact comparisons cannot be computed."
            ),
            "city_insights": [],
            "temperature_insights": [],
            "business_implications": [
                "Retry the Open-Meteo weather fetch before making weather-linked policy decisions."
            ],
            "sample_size_warnings": [
                "0 weather-matched bookings available; weather metrics are omitted to avoid misleading results."
            ],
            "methodology_note": methodology_note,
        }

    warnings: list[str] = []
    heavy = rain_comp["heavy_rain"]
    non_heavy = rain_comp["non_heavy_rain"]
    diff_pp = rain_comp["percentage_point_diff"]

    if heavy["total_bookings"] == 0:
        warnings.append(
            f"No bookings occurred on heavy-rain days (>={rain_mm:.0f}mm) in the current selection."
        )
    elif heavy["total_bookings"] < min_sample_size:
        warnings.append(
            f"Small sample size for heavy-rain bookings (n={heavy['total_bookings']} < {min_sample_size}); interpret rate differences cautiously."
        )
    if 0 < non_heavy["total_bookings"] < min_sample_size:
        warnings.append(
            f"Small sample size for non-heavy-rain bookings (n={non_heavy['total_bookings']} < {min_sample_size})."
        )

    if diff_pp is not None:
        direction = "higher" if diff_pp >= 0 else "lower"
        headline = (
            f"Heavy-rain check-ins (>={rain_mm:.0f}mm) show {abs(diff_pp):.2f} pp {direction} "
            f"cancellation rate ({heavy['cancellation_rate_pct']:.2f}% vs {non_heavy['cancellation_rate_pct']:.2f}%)."
        )
        rain_sentence = (
            f"Across {rain_comp['bookings_with_weather']:,} weather-matched bookings spanning "
            f"{rain_comp['distinct_weather_dates']} distinct check-in dates, heavy-rain days (>={rain_mm:.0f}mm) "
            f"record a {heavy['cancellation_rate_pct']:.2f}% cancellation rate "
            f"({heavy['cancelled_bookings']}/{heavy['total_bookings']} bookings across {rain_comp['heavy_rain_dates']} dates) "
            f"compared to {non_heavy['cancellation_rate_pct']:.2f}% "
            f"({non_heavy['cancelled_bookings']}/{non_heavy['total_bookings']} bookings across {rain_comp['non_heavy_rain_dates']} dates) "
            f"on non-heavy-rain days—a {diff_pp:+.2f} percentage-point difference."
        )
    else:
        headline = (
            f"Overall cancellation rate is {overall['cancellation_rate_pct']:.2f}% "
            f"({overall['cancelled_bookings']}/{overall['total_bookings']})."
        )
        rain_sentence = (
            f"Across {rain_comp['bookings_with_weather']:,} weather-matched bookings "
            f"({rain_comp['distinct_weather_dates']} distinct dates), only one precipitation group is present, "
            f"so a heavy-vs-non-heavy percentage-point difference cannot be computed."
        )

    # City-level insights
    city_insights: list[dict[str, Any]] = []
    city_clauses: list[str] = []
    for city in sorted(df["property_city"].unique()):
        c_df = df[df["property_city"] == city]
        c_overall = _aggregate_counts(c_df)
        c_rain = compute_rain_comparison(c_df, rain_mm=rain_mm)
        c_heavy = c_rain["heavy_rain"]
        c_non = c_rain["non_heavy_rain"]
        c_diff = c_rain["percentage_point_diff"]

        if 0 < c_heavy["total_bookings"] < min_sample_size:
            warnings.append(
                f"{city} heavy-rain group has a small sample (n={c_heavy['total_bookings']} < {min_sample_size})."
            )

        if c_diff is not None:
            text = (
                f"In {city}, heavy-rain days show {c_heavy['cancellation_rate_pct']:.2f}% cancellations "
                f"({c_heavy['cancelled_bookings']}/{c_heavy['total_bookings']}) vs "
                f"{c_non['cancellation_rate_pct']:.2f}% ({c_non['cancelled_bookings']}/{c_non['total_bookings']}) "
                f"on non-heavy-rain days ({c_diff:+.2f} pp; {c_rain['distinct_weather_dates']} dates)."
            )
            city_clauses.append(text)
        else:
            text = (
                f"In {city}, overall cancellation rate is {c_overall['cancellation_rate_pct']:.2f}% "
                f"({c_overall['cancelled_bookings']}/{c_overall['total_bookings']}), with insufficient "
                "heavy/non-heavy contrast."
            )

        city_insights.append(
            {
                "city": city,
                "total_bookings": c_overall["total_bookings"],
                "cancellation_rate_pct": c_overall["cancellation_rate_pct"],
                "heavy_rain_cancel_rate_pct": c_heavy["cancellation_rate_pct"],
                "non_heavy_rain_cancel_rate_pct": c_non["cancellation_rate_pct"],
                "percentage_point_diff": c_diff,
                "distinct_weather_dates": c_rain["distinct_weather_dates"],
                "insight_text": text,
            }
        )

    # Temperature insights
    temp_df = compute_rate_metrics(valid_w, ["temp_category"])
    temp_insights: list[dict[str, Any]] = []
    for _, row in temp_df.iterrows():
        n = int(row["total_bookings"])
        if n < min_sample_size:
            warnings.append(
                f"Temperature category '{row['temp_category']}' has a small sample (n={n} < {min_sample_size})."
            )
        temp_insights.append(
            {
                "category": row["temp_category"],
                "total_bookings": n,
                "cancelled_bookings": int(row["cancelled_bookings"]),
                "cancellation_rate_pct": float(row["cancellation_rate_pct"]),
                "no_show_rate_pct": float(row["no_show_rate_pct"]),
            }
        )

    # Business implications grounded in calculated gaps
    implications: list[str] = []
    if diff_pp is not None and diff_pp >= 5.0:
        implications.append(
            f"Heavy-rain dates (>={rain_mm:.0f}mm) exhibit a {diff_pp:+.2f} pp cancellation lift; "
            "prioritize proactive flexible-rescheduling nudges and rain-linked protection for high-rain windows."
        )
    elif diff_pp is not None:
        implications.append(
            f"The heavy-rain cancellation difference ({diff_pp:+.2f} pp) is modest in the current slice; "
            "monitor segment and channel mix before applying broad policy changes."
        )

    top_city = max(
        (ci for ci in city_insights if ci["percentage_point_diff"] is not None),
        key=lambda x: x["percentage_point_diff"],
        default=None,
    )
    if top_city and top_city["percentage_point_diff"] is not None:
        implications.append(
            f"{top_city['city']} shows the largest heavy-rain cancellation gap "
            f"({top_city['percentage_point_diff']:+.2f} pp), making it the primary target for localized "
            "monsoon/weather-disruption messaging."
        )

    implications.append(
        f"Overall no-show rate is {overall['no_show_rate_pct']:.2f}% "
        f"({overall['no_show_bookings']}/{overall['total_bookings']}); retain both Cancelled and No-Show "
        "segments in attrition tracking while excluding them from realized revenue."
    )

    summary_parts = [
        f"In the current selection (n={overall['total_bookings']:,} bookings; "
        f"overall cancellation rate {overall['cancellation_rate_pct']:.2f}%, "
        f"no-show rate {overall['no_show_rate_pct']:.2f}%), " + rain_sentence
    ]
    if city_clauses:
        summary_parts.append(" ".join(city_clauses))

    return {
        "weather_available": True,
        "headline": headline,
        "summary_text": " ".join(summary_parts),
        "city_insights": city_insights,
        "temperature_insights": temp_insights,
        "business_implications": implications,
        "sample_size_warnings": warnings,
        "methodology_note": methodology_note,
    }


def build_summary_table(df: pd.DataFrame) -> pd.DataFrame:
    """Build a unified summary table across Combined, Goa, and Manali scopes."""
    scopes: list[tuple[str, pd.DataFrame]] = [("Combined", df)]
    for city in sorted(df["property_city"].unique()):
        scopes.append((city, df[df["property_city"] == city]))

    records: list[dict[str, Any]] = []
    for scope_name, scope_df in scopes:
        overall = _aggregate_counts(scope_df)
        overall.update({"scope": scope_name, "dimension": "Overall", "category": "All Bookings"})
        records.append(overall)

        weather_valid = scope_df[scope_df["weather_category"] != "Missing Weather"]
        for dim_name, col in [
            ("Rain Category", "rain_category"),
            ("Temperature Category", "temp_category"),
            ("Combined Weather", "weather_category"),
        ]:
            if weather_valid.empty:
                continue
            stats_df = compute_rate_metrics(weather_valid, [col])
            for _, r in stats_df.iterrows():
                rec = r.to_dict()
                cat_val = rec.pop(col)
                rec.update({"scope": scope_name, "dimension": dim_name, "category": cat_val})
                records.append(rec)

    cols = [
        "scope",
        "dimension",
        "category",
        "total_bookings",
        "completed_bookings",
        "cancelled_bookings",
        "no_show_bookings",
        "cancellation_rate_pct",
        "no_show_rate_pct",
    ]
    return pd.DataFrame(records)[cols]


def generate_charts(
    enriched_df: pd.DataFrame,
    weather_df: pd.DataFrame,
    output_dir: str | Path,
) -> list[Path]:
    """Generate and save the three required analysis PNG charts."""
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mtick
    import seaborn as sns

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    sns.set_theme(style="whitegrid", context="notebook")

    valid_df = enriched_df[enriched_df["weather_category"] != "Missing Weather"].copy()
    saved_paths: list[Path] = []

    if valid_df.empty:
        logger.warning("No valid weather data available; skipping chart generation.")
        return saved_paths

    # 1. Weather vs Cancellation Rate (Heavy Rain vs Non-Heavy Rain)
    rain_stats = compute_rate_metrics(valid_df, ["rain_category"])
    order_rain = ["Non-Heavy Rain (<20mm)", "Heavy Rain (>=20mm)"]
    rain_stats["rain_category"] = pd.Categorical(
        rain_stats["rain_category"], categories=order_rain, ordered=True
    )
    rain_stats = rain_stats.sort_values("rain_category").dropna(subset=["rain_category"])

    fig, ax = plt.subplots(figsize=(8, 5))
    colors = ["#4C72B0", "#DD8452"]
    bars = ax.bar(
        rain_stats["rain_category"].astype(str),
        rain_stats["cancellation_rate_pct"],
        color=colors[: len(rain_stats)],
        width=0.5,
    )
    for bar, (_, row) in zip(bars, rain_stats.iterrows()):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 0.6,
            f"{row['cancellation_rate_pct']:.1f}%\n(n={int(row['total_bookings'])})",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
        )
    ax.set_title("Cancellation Rate: Heavy Rain vs Non-Heavy Rain Days (Goa & Manali, 2024)", pad=14)
    ax.set_xlabel("Precipitation Category on Check-in Date")
    ax.set_ylabel("Cancellation Rate (%)")
    ax.set_ylim(0, max(rain_stats["cancellation_rate_pct"].max() * 1.25, 10))
    ax.yaxis.set_major_formatter(mtick.PercentFormatter())
    plt.tight_layout()
    p1 = out_path / "weather_vs_cancellation.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    saved_paths.append(p1)

    # 2. City-wise Weather Impact
    city_stats = compute_rate_metrics(valid_df, ["property_city", "weather_category"])
    cat_order = ["Normal", "Heavy Rain", "Extreme Heat", "Extreme Cold"]
    city_stats["weather_category"] = pd.Categorical(
        city_stats["weather_category"], categories=cat_order, ordered=True
    )
    city_stats = city_stats.sort_values(["weather_category", "property_city"])

    fig, ax = plt.subplots(figsize=(10, 5.5))
    sns.barplot(
        data=city_stats,
        x="weather_category",
        y="cancellation_rate_pct",
        hue="property_city",
        palette={"Goa": "#1f77b4", "Manali": "#2ca02c"},
        ax=ax,
    )
    for container in ax.containers:
        labels = []
        for bar in container:
            h = bar.get_height()
            if pd.isna(h) or h == 0:
                labels.append("")
            else:
                labels.append(f"{h:.1f}%")
        ax.bar_label(container, labels=labels, padding=3, fontsize=9)
    ax.set_title("City-Wise Cancellation Rate Across Weather Categories (2024)", pad=14)
    ax.set_xlabel("Combined Weather Category on Check-in Date")
    ax.set_ylabel("Cancellation Rate (%)")
    ax.set_ylim(0, max(city_stats["cancellation_rate_pct"].max() * 1.25, 10))
    ax.yaxis.set_major_formatter(mtick.PercentFormatter())
    ax.legend(title="City")
    plt.tight_layout()
    p2 = out_path / "city_weather_comparison.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    saved_paths.append(p2)

    # 3. Weather Distribution (Precipitation & Max Temp across analyzed dates)
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    if not weather_df.empty:
        sns.histplot(
            data=weather_df,
            x="precipitation_sum",
            hue="property_city",
            bins=30,
            kde=False,
            element="step",
            ax=axes[0],
        )
        axes[0].axvline(HEAVY_RAIN_MM, color="red", linestyle="--", linewidth=1.2, label="20mm Threshold")
        axes[0].set_title("Daily Precipitation Distribution (2024)")
        axes[0].set_xlabel("Daily Precipitation (mm)")
        axes[0].set_ylabel("Number of Days")

        sns.histplot(
            data=weather_df,
            x="temperature_2m_max",
            hue="property_city",
            bins=30,
            kde=True,
            element="step",
            ax=axes[1],
        )
        axes[1].axvline(EXTREME_COLD_C, color="blue", linestyle="--", linewidth=1.2, label="5°C Threshold")
        axes[1].axvline(EXTREME_HEAT_C, color="orange", linestyle="--", linewidth=1.2, label="35°C Threshold")
        axes[1].set_title("Daily Max Temperature Distribution (2024)")
        axes[1].set_xlabel("Max Temperature (°C)")
        axes[1].set_ylabel("Number of Days")

    plt.suptitle("Historical Weather Patterns for Goa & Manali Check-in Dates (2024)", y=1.02)
    plt.tight_layout()
    p3 = out_path / "weather_distribution.png"
    fig.savefig(p3, dpi=150, bbox_inches="tight")
    plt.close(fig)
    saved_paths.append(p3)

    return saved_paths


def run_pipeline(base_dir: str | Path | None = None) -> dict[str, Any]:
    """Execute the full Weather-Cancellation analysis pipeline."""
    root = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent
    data_path = root / "data" / "hotel_bookings.csv"
    output_dir = root / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    bookings_df, cleaning_stats = load_and_clean_bookings(data_path)
    weather_df, fetch_status = fetch_weather_for_bookings(bookings_df)
    merged_df, merge_validation = merge_bookings_with_weather(bookings_df, weather_df)
    enriched_df = classify_weather(merged_df)
    summary_df = build_summary_table(enriched_df)

    enriched_path = output_dir / "weather_enriched_bookings.csv"
    summary_path = output_dir / "weather_summary.csv"
    enriched_df.to_csv(enriched_path, index=False)
    summary_df.to_csv(summary_path, index=False)

    chart_paths = generate_charts(enriched_df, weather_df, output_dir)

    return {
        "cleaning_stats": cleaning_stats,
        "fetch_status": fetch_status,
        "merge_validation": merge_validation,
        "summary_df": summary_df,
        "enriched_path": enriched_path,
        "summary_path": summary_path,
        "chart_paths": chart_paths,
    }


if __name__ == "__main__":
    results = run_pipeline()
    print("=== Cleaning Stats ===")
    for k, v in results["cleaning_stats"].items():
        print(f"  {k}: {v}")
    print("\n=== API Fetch Status ===")
    for k, v in results["fetch_status"].items():
        print(f"  {k}: {v}")
    print("\n=== Merge Validation ===")
    for k, v in results["merge_validation"].items():
        print(f"  {k}: {v}")
    print("\n=== Summary Table ===")
    print(results["summary_df"].to_string(index=False))
