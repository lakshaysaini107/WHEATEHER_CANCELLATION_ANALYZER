"""FastAPI backend for TravClan Weather Intelligence."""

from __future__ import annotations

import io
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import weather_analyzer as wa  # noqa: E402

DATA_PATH = ROOT_DIR / "data" / "hotel_bookings.csv"
PIPELINE_CACHE_TTL_SECONDS = 3600

app = FastAPI(
    title="TravClan Weather Intelligence API",
    version="1.0.0",
    description="FastAPI analytical backend powered by the TravClan Pandas & Open-Meteo engine.",
)

allowed_origins_env = os.getenv("ALLOWED_ORIGINS", "*")
allowed_origins = [o.strip() for o in allowed_origins_env.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class RefreshRequest(BaseModel):
    force: bool = Field(default=False, description="Bypass weather cache and re-fetch Open-Meteo.")


class HealthResponse(BaseModel):
    status: str
    dataset_loaded: bool
    raw_records: int
    cleaned_scope_records: int
    api_status: dict[str, str]
    weather_available: bool
    cache: dict[str, Any]
    last_refreshed_epoch: float | None


class _PipelineState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loaded_at: float | None = None
        self._merged_df: pd.DataFrame | None = None
        self._weather_df: pd.DataFrame | None = None
        self._cleaning_stats: dict[str, Any] = {}
        self._fetch_status: dict[str, str] = {}
        self._merge_validation: dict[str, Any] = {}

    def get_data(
        self, force_refresh: bool = False
    ) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any], dict[str, str], dict[str, Any], float]:
        with self._lock:
            now = time.time()
            is_fresh = (
                self._merged_df is not None
                and self._loaded_at is not None
                and (now - self._loaded_at) < PIPELINE_CACHE_TTL_SECONDS
            )
            if is_fresh and not force_refresh:
                assert self._merged_df is not None
                assert self._weather_df is not None
                assert self._loaded_at is not None
                return (
                    self._merged_df,
                    self._weather_df,
                    self._cleaning_stats,
                    self._fetch_status,
                    self._merge_validation,
                    self._loaded_at,
                )

            if not DATA_PATH.exists():
                raise FileNotFoundError(f"Dataset not found at {DATA_PATH}")

            if force_refresh:
                wa.clear_weather_cache()

            bookings_df, cleaning_stats = wa.load_and_clean_bookings(DATA_PATH)
            weather_df, fetch_status = wa.fetch_weather_for_bookings(
                bookings_df, use_cache=True, force_refresh=force_refresh
            )
            merged_df, merge_validation = wa.merge_bookings_with_weather(bookings_df, weather_df)

            self._merged_df = merged_df
            self._weather_df = weather_df
            self._cleaning_stats = cleaning_stats
            self._fetch_status = fetch_status
            self._merge_validation = merge_validation
            self._loaded_at = now

            return (
                merged_df,
                weather_df,
                cleaning_stats,
                fetch_status,
                merge_validation,
                now,
            )


_state = _PipelineState()


def _load_filtered(
    city: str | None = None,
    segment: str | None = None,
    channel: str | None = None,
    rain_mm: float = wa.HEAVY_RAIN_MM,
    heat_c: float = wa.EXTREME_HEAT_C,
    cold_c: float = wa.EXTREME_COLD_C,
    weather_category: str | None = None,
    rain_category: str | None = None,
    search: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any], dict[str, str], dict[str, Any]]:
    if cold_c >= heat_c:
        raise HTTPException(
            status_code=422,
            detail="cold_c must be strictly less than heat_c.",
        )
    try:
        merged_df, weather_df, cleaning_stats, fetch_status, merge_validation, _ = _state.get_data()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    classified = wa.classify_weather(merged_df, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c)
    filtered = wa.filter_bookings(
        classified,
        city=city,
        segment=segment,
        channel=channel,
        weather_category=weather_category,
        rain_category=rain_category,
        search=search,
    )
    return classified, filtered, weather_df, cleaning_stats, fetch_status, merge_validation


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    try:
        merged_df, weather_df, cleaning_stats, fetch_status, _, loaded_at = _state.get_data()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return HealthResponse(
        status="ok",
        dataset_loaded=True,
        raw_records=cleaning_stats.get("raw_total", 0),
        cleaned_scope_records=len(merged_df),
        api_status=fetch_status,
        weather_available=not weather_df.empty,
        cache=wa.get_weather_cache_info(),
        last_refreshed_epoch=loaded_at,
    )


@app.get("/api/summary")
def get_summary(
    city: str | None = Query(default=None),
    segment: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    rain_mm: float = Query(default=wa.HEAVY_RAIN_MM, ge=5.0, le=100.0),
    heat_c: float = Query(default=wa.EXTREME_HEAT_C, ge=20.0, le=50.0),
    cold_c: float = Query(default=wa.EXTREME_COLD_C, ge=-10.0, le=20.0),
) -> dict[str, Any]:
    classified, filtered, _, cleaning_stats, fetch_status, merge_validation = _load_filtered(
        city=city, segment=segment, channel=channel, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c
    )
    overview = wa.compute_overview_metrics(filtered, rain_mm=rain_mm)
    summary_df = wa.build_summary_table(filtered) if not filtered.empty else pd.DataFrame()

    return {
        "overview": overview,
        "filters": {
            "cities": sorted(classified["property_city"].unique().tolist()),
            "segments": sorted(classified["customer_segment"].unique().tolist()),
            "channels": sorted(classified["booking_channel"].unique().tolist()),
        },
        "thresholds": {"rain_mm": rain_mm, "heat_c": heat_c, "cold_c": cold_c},
        "audit": {
            "cleaning_stats": cleaning_stats,
            "fetch_status": fetch_status,
            "merge_validation": merge_validation,
        },
        "summary_table": summary_df.to_dict(orient="records"),
    }


@app.get("/api/weather-analysis")
def get_weather_analysis(
    city: str | None = Query(default=None),
    segment: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    rain_mm: float = Query(default=wa.HEAVY_RAIN_MM, ge=5.0, le=100.0),
    heat_c: float = Query(default=wa.EXTREME_HEAT_C, ge=20.0, le=50.0),
    cold_c: float = Query(default=wa.EXTREME_COLD_C, ge=-10.0, le=20.0),
) -> dict[str, Any]:
    _, filtered, weather_df, _, fetch_status, _ = _load_filtered(
        city=city, segment=segment, channel=channel, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c
    )
    rain_comp = wa.compute_rain_comparison(filtered, rain_mm=rain_mm)
    valid_w = filtered[filtered["weather_category"] != "Missing Weather"]

    rain_breakdown = (
        wa.compute_rate_metrics(valid_w, ["rain_category"]).to_dict(orient="records")
        if not valid_w.empty
        else []
    )
    temp_breakdown = (
        wa.compute_rate_metrics(valid_w, ["temp_category"]).to_dict(orient="records")
        if not valid_w.empty
        else []
    )
    combined_breakdown = (
        wa.compute_rate_metrics(valid_w, ["weather_category"]).to_dict(orient="records")
        if not valid_w.empty
        else []
    )

    w_view = weather_df
    if city and city != "All Cities" and not weather_df.empty:
        w_view = weather_df[weather_df["property_city"] == city]

    daily_weather: list[dict[str, Any]] = []
    if not w_view.empty:
        w_serial = w_view.copy()
        w_serial["weather_date"] = w_serial["weather_date"].dt.strftime("%Y-%m-%d")
        w_serial = w_serial.where(pd.notna(w_serial), None)
        daily_weather = w_serial.to_dict(orient="records")

    return {
        "weather_available": rain_comp["weather_available"],
        "fetch_status": fetch_status,
        "thresholds": {"rain_mm": rain_mm, "heat_c": heat_c, "cold_c": cold_c},
        "rain_comparison": rain_comp,
        "rain_breakdown": rain_breakdown,
        "temperature_breakdown": temp_breakdown,
        "combined_breakdown": combined_breakdown,
        "daily_weather": daily_weather,
    }


@app.get("/api/city-comparison")
def get_city_comparison(
    segment: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    rain_mm: float = Query(default=wa.HEAVY_RAIN_MM, ge=5.0, le=100.0),
    heat_c: float = Query(default=wa.EXTREME_HEAT_C, ge=20.0, le=50.0),
    cold_c: float = Query(default=wa.EXTREME_COLD_C, ge=-10.0, le=20.0),
) -> dict[str, Any]:
    _, filtered, _, _, fetch_status, _ = _load_filtered(
        city=None, segment=segment, channel=channel, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c
    )
    comparison = wa.compute_city_comparison(filtered, rain_mm=rain_mm)
    insights = wa.compute_dynamic_insights(
        filtered, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c
    )
    return {
        "fetch_status": fetch_status,
        "thresholds": {"rain_mm": rain_mm, "heat_c": heat_c, "cold_c": cold_c},
        "cities": comparison["cities"],
        "city_insights": insights["city_insights"],
    }


@app.get("/api/insights")
def get_insights(
    city: str | None = Query(default=None),
    segment: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    rain_mm: float = Query(default=wa.HEAVY_RAIN_MM, ge=5.0, le=100.0),
    heat_c: float = Query(default=wa.EXTREME_HEAT_C, ge=20.0, le=50.0),
    cold_c: float = Query(default=wa.EXTREME_COLD_C, ge=-10.0, le=20.0),
) -> dict[str, Any]:
    _, filtered, _, _, _, _ = _load_filtered(
        city=city, segment=segment, channel=channel, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c
    )
    return wa.compute_dynamic_insights(
        filtered, rain_mm=rain_mm, heat_c=heat_c, cold_c=cold_c
    )


@app.get("/api/bookings", response_model=None)
def get_bookings(
    city: str | None = Query(default=None),
    segment: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    weather_category: str | None = Query(default=None),
    rain_category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    rain_mm: float = Query(default=wa.HEAVY_RAIN_MM, ge=5.0, le=100.0),
    heat_c: float = Query(default=wa.EXTREME_HEAT_C, ge=20.0, le=50.0),
    cold_c: float = Query(default=wa.EXTREME_COLD_C, ge=-10.0, le=20.0),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    format: Literal["json", "csv"] = Query(default="json"),
) -> dict[str, Any] | StreamingResponse:
    _, filtered, _, _, _, _ = _load_filtered(
        city=city,
        segment=segment,
        channel=channel,
        rain_mm=rain_mm,
        heat_c=heat_c,
        cold_c=cold_c,
        weather_category=weather_category,
        rain_category=rain_category,
        search=search,
    )

    if format == "csv":
        csv_buf = io.StringIO()
        filtered.to_csv(csv_buf, index=False)
        csv_buf.seek(0)
        return StreamingResponse(
            iter([csv_buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="filtered_weather_bookings.csv"'},
        )

    total = len(filtered)
    start = (page - 1) * page_size
    end = start + page_size
    page_df = filtered.iloc[start:end].copy()

    for col in ("customer_signup_date", "booking_date", "checkin_date", "checkout_date", "weather_date"):
        if col in page_df.columns:
            page_df[col] = pd.to_datetime(page_df[col], errors="coerce").dt.strftime("%Y-%m-%d")

    page_df = page_df.astype(object).where(pd.notna(page_df), None)

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "records": page_df.to_dict(orient="records"),
    }


@app.post("/api/refresh")
def refresh_analysis(body: RefreshRequest | None = None, force: bool = Query(default=False)) -> dict[str, Any]:
    use_force = force or (body.force if body is not None else False)
    try:
        merged_df, weather_df, cleaning_stats, fetch_status, merge_validation, loaded_at = (
            _state.get_data(force_refresh=use_force)
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "status": "refreshed" if use_force else "verified_cache",
        "force_used": use_force,
        "cleaned_scope_records": len(merged_df),
        "weather_available": not weather_df.empty,
        "cleaning_stats": cleaning_stats,
        "fetch_status": fetch_status,
        "merge_validation": merge_validation,
        "cache": wa.get_weather_cache_info(),
        "last_refreshed_epoch": loaded_at,
    }
