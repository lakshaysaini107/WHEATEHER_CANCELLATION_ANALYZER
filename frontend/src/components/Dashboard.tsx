"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  Building2,
  CheckCircle2,
  CloudRain,
  Database,
  Download,
  FileSpreadsheet,
  Info,
  Lightbulb,
  RefreshCw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Thermometer,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiGet, apiPost, getBookingsCsvUrl } from "@/lib/api";
import type {
  BookingsResponse,
  CityComparisonResponse,
  InsightsResponse,
  RefreshResponse,
  SummaryResponse,
  WeatherAnalysisResponse,
} from "@/lib/types";

type TabId =
  | "overview"
  | "weather"
  | "cities"
  | "insights"
  | "explorer"
  | "audit";

const TABS: { id: TabId; label: string; icon: React.ReactNode }[] = [
  { id: "overview", label: "Overview", icon: <BarChart3 className="h-4 w-4" /> },
  { id: "weather", label: "Weather Impact", icon: <CloudRain className="h-4 w-4" /> },
  { id: "cities", label: "City Comparison", icon: <Building2 className="h-4 w-4" /> },
  { id: "insights", label: "Business Insights", icon: <Lightbulb className="h-4 w-4" /> },
  { id: "explorer", label: "Data Explorer", icon: <FileSpreadsheet className="h-4 w-4" /> },
  { id: "audit", label: "Data Quality & API Audit", icon: <ShieldCheck className="h-4 w-4" /> },
];

function formatCurrencyINR(val: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(val);
}

function StatusBadge({ status }: { status: string }) {
  const ok = status.startsWith("success") || status.startsWith("cached");
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
        ok ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200" : "bg-amber-50 text-amber-800 ring-1 ring-amber-200"
      }`}
    >
      {ok ? <CheckCircle2 className="h-3 w-3" /> : <AlertTriangle className="h-3 w-3" />}
      {status}
    </span>
  );
}

export default function Dashboard() {
  const [activeTab, setActiveTab] = useState<TabId>("overview");

  // Global filters & analytical thresholds
  const [city, setCity] = useState<string>("All Cities");
  const [segment, setSegment] = useState<string>("All Segments");
  const [channel, setChannel] = useState<string>("All Channels");
  const [rainMm, setRainMm] = useState<number>(20);
  const [heatC, setHeatC] = useState<number>(35);
  const [coldC, setColdC] = useState<number>(5);

  // Explorer-specific filters
  const [search, setSearch] = useState<string>("");
  const [weatherCatFilter, setWeatherCatFilter] = useState<string>("All");
  const [page, setPage] = useState<number>(1);
  const pageSize = 20;

  // Data state
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [weatherData, setWeatherData] = useState<WeatherAnalysisResponse | null>(null);
  const [cityData, setCityData] = useState<CityComparisonResponse | null>(null);
  const [insights, setInsights] = useState<InsightsResponse | null>(null);
  const [bookings, setBookings] = useState<BookingsResponse | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshNotice, setRefreshNotice] = useState<string | null>(null);

  const commonParams = useMemo(
    () => ({
      city,
      segment,
      channel,
      rain_mm: rainMm,
      heat_c: heatC,
      cold_c: coldC,
    }),
    [city, segment, channel, rainMm, heatC, coldC]
  );

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, weatherRes, cityRes, insightRes] = await Promise.all([
        apiGet<SummaryResponse>("/api/summary", commonParams),
        apiGet<WeatherAnalysisResponse>("/api/weather-analysis", commonParams),
        apiGet<CityComparisonResponse>("/api/city-comparison", {
          segment,
          channel,
          rain_mm: rainMm,
          heat_c: heatC,
          cold_c: coldC,
        }),
        apiGet<InsightsResponse>("/api/insights", commonParams),
      ]);
      setSummary(sumRes);
      setWeatherData(weatherRes);
      setCityData(cityRes);
      setInsights(insightRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load analytics data.");
    } finally {
      setLoading(false);
    }
  }, [commonParams, segment, channel, rainMm, heatC, coldC]);

  const loadBookings = useCallback(async () => {
    try {
      const res = await apiGet<BookingsResponse>("/api/bookings", {
        ...commonParams,
        weather_category: weatherCatFilter,
        search,
        page,
        page_size: pageSize,
      });
      setBookings(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load booking records.");
    }
  }, [commonParams, weatherCatFilter, search, page]);

  useEffect(() => {
    loadAnalytics();
  }, [loadAnalytics]);

  useEffect(() => {
    loadBookings();
  }, [loadBookings]);

  const handleSafeRefresh = async () => {
    setRefreshing(true);
    setRefreshNotice(null);
    try {
      const res = await apiPost<RefreshResponse>("/api/refresh", { force: false });
      await Promise.all([loadAnalytics(), loadBookings()]);
      setRefreshNotice(
        res.status === "verified_cache"
          ? "Analysis verified from warm cache (no redundant Open-Meteo API calls)."
          : "Analysis refreshed from Open-Meteo."
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Refresh failed.");
    } finally {
      setRefreshing(false);
    }
  };

  const resetFilters = () => {
    setCity("All Cities");
    setSegment("All Segments");
    setChannel("All Channels");
    setRainMm(20);
    setHeatC(35);
    setColdC(5);
    setWeatherCatFilter("All");
    setSearch("");
    setPage(1);
  };

  const apiConnected = useMemo(() => {
    if (!summary) return false;
    return Object.values(summary.audit.fetch_status).some(
      (s) => s.startsWith("success") || s.startsWith("cached")
    );
  }, [summary]);

  // Grouped chart data for City Comparison tab
  const cityGroupedChartData = useMemo(() => {
    if (!cityData) return [];
    const categories = ["Normal", "Heavy Rain", "Extreme Heat", "Extreme Cold"];
    return categories.map((cat) => {
      const row: Record<string, string | number> = { category: cat };
      cityData.cities.forEach((c) => {
        const match = c.weather_breakdown.find((w) => w.weather_category === cat);
        row[c.city] = match ? match.cancellation_rate_pct : 0;
        row[`${c.city}_n`] = match ? match.total_bookings : 0;
      });
      return row;
    });
  }, [cityData]);

  // Daily weather binned summary for Weather Impact tab
  const monthlyWeatherSummary = useMemo(() => {
    if (!weatherData || !weatherData.daily_weather.length) return [];
    const byMonth = new Map<
      string,
      { month: string; heavyRainDays: number; avgMaxTemp: number; count: number }
    >();
    weatherData.daily_weather.forEach((d) => {
      const month = d.weather_date.slice(0, 7);
      const cur = byMonth.get(month) || { month, heavyRainDays: 0, avgMaxTemp: 0, count: 0 };
      if ((d.precipitation_sum ?? 0) >= rainMm) cur.heavyRainDays += 1;
      if (d.temperature_2m_max !== null) {
        cur.avgMaxTemp += d.temperature_2m_max;
        cur.count += 1;
      }
      byMonth.set(month, cur);
    });
    return Array.from(byMonth.values())
      .sort((a, b) => a.month.localeCompare(b.month))
      .map((m) => ({
        month: m.month,
        heavyRainDays: m.heavyRainDays,
        avgMaxTemp: m.count ? Number((m.avgMaxTemp / m.count).toFixed(1)) : 0,
      }));
  }, [weatherData, rainMm]);

  const csvDownloadHref = getBookingsCsvUrl({
    ...commonParams,
    weather_category: weatherCatFilter,
    search,
  });

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Header */}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-5 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-8">
          <div>
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-white shadow-sm">
                <CloudRain className="h-5 w-5" />
              </div>
              <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
                TravClan Weather Intelligence
              </h1>
            </div>
            <p className="mt-1 text-sm text-slate-500">
              Goa &amp; Manali 2024 Hotel Bookings merged with Open-Meteo ERA5 Historical Weather
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${
                apiConnected
                  ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                  : "bg-amber-50 text-amber-800 ring-1 ring-amber-200"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  apiConnected ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              {apiConnected ? "Open-Meteo Connected" : "Weather API Unavailable"}
            </div>

            <button
              type="button"
              onClick={handleSafeRefresh}
              disabled={refreshing}
              className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
              {refreshing ? "Refreshing..." : "Refresh Analysis"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        {refreshNotice && (
          <div className="mb-4 flex items-center justify-between rounded-lg border border-blue-200 bg-blue-50 px-4 py-2.5 text-xs font-medium text-blue-800">
            <span>{refreshNotice}</span>
            <button
              type="button"
              onClick={() => setRefreshNotice(null)}
              className="ml-4 text-blue-600 hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Filter & Threshold Control Bar */}
        <section className="mb-6 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <SlidersHorizontal className="h-3.5 w-3.5" />
              Filters &amp; Analytical Thresholds
            </div>
            <button
              type="button"
              onClick={resetFilters}
              className="text-xs font-medium text-blue-600 hover:text-blue-700 hover:underline"
            >
              Reset Defaults
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Property City</label>
              <select
                value={city}
                onChange={(e) => {
                  setCity(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
              >
                <option value="All Cities">All Cities</option>
                {(summary?.filters.cities || ["Goa", "Manali"]).map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Customer Segment</label>
              <select
                value={segment}
                onChange={(e) => {
                  setSegment(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
              >
                <option value="All Segments">All Segments</option>
                {(summary?.filters.segments || []).map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Booking Channel</label>
              <select
                value={channel}
                onChange={(e) => {
                  setChannel(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
              >
                <option value="All Channels">All Channels</option>
                {(summary?.filters.channels || []).map((ch) => (
                  <option key={ch} value={ch}>
                    {ch}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                Heavy Rain (&ge; {rainMm} mm)
              </label>
              <input
                type="range"
                min={5}
                max={50}
                step={1}
                value={rainMm}
                onChange={(e) => setRainMm(Number(e.target.value))}
                className="mt-2 w-full accent-blue-600"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                Extreme Heat (&ge; {heatC} &deg;C)
              </label>
              <input
                type="range"
                min={28}
                max={42}
                step={1}
                value={heatC}
                onChange={(e) => setHeatC(Number(e.target.value))}
                className="mt-2 w-full accent-orange-500"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                Extreme Cold (&le; {coldC} &deg;C)
              </label>
              <input
                type="range"
                min={0}
                max={15}
                step={1}
                value={coldC}
                onChange={(e) => setColdC(Number(e.target.value))}
                className="mt-2 w-full accent-sky-600"
              />
            </div>
          </div>
        </section>

        {/* Navigation Tabs */}
        <nav className="mb-6 flex gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-sm">
          {TABS.map((t) => {
            const active = activeTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setActiveTab(t.id)}
                className={`inline-flex shrink-0 items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-blue-600 text-white shadow-sm"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                {t.icon}
                {t.label}
              </button>
            );
          })}
        </nav>

        {loading && !summary ? (
          <div className="rounded-xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-500 shadow-sm">
            Loading TravClan Weather Intelligence...
          </div>
        ) : (
          <>
            {/* 1. OVERVIEW */}
            {activeTab === "overview" && summary && (
              <div className="space-y-6">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <p className="text-xs font-medium text-slate-500">Total Bookings</p>
                    <p className="mt-1 text-2xl font-bold text-slate-900">
                      {summary.overview.total_bookings.toLocaleString()}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {summary.overview.distinct_weather_dates} distinct dates
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <p className="text-xs font-medium text-slate-500">Cancellation Rate</p>
                    <p className="mt-1 text-2xl font-bold text-rose-600">
                      {summary.overview.cancellation_rate_pct.toFixed(2)}%
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {summary.overview.cancelled_bookings.toLocaleString()} cancelled
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <p className="text-xs font-medium text-slate-500">No-Show Rate</p>
                    <p className="mt-1 text-2xl font-bold text-amber-600">
                      {summary.overview.no_show_rate_pct.toFixed(2)}%
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {summary.overview.no_show_bookings.toLocaleString()} no-shows
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <p className="text-xs font-medium text-slate-500">Completed Bookings</p>
                    <p className="mt-1 text-2xl font-bold text-emerald-600">
                      {summary.overview.completed_bookings.toLocaleString()}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {formatCurrencyINR(summary.overview.realized_revenue)} realized
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <p className="text-xs font-medium text-slate-500">Weather Coverage</p>
                    <p className="mt-1 text-2xl font-bold text-blue-600">
                      {summary.overview.weather_coverage_pct.toFixed(1)}%
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {summary.overview.bookings_with_weather.toLocaleString()} matched
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <p className="text-xs font-medium text-slate-500">API Connection</p>
                    <div className="mt-2 space-y-1">
                      {Object.entries(summary.audit.fetch_status).map(([cName, st]) => (
                        <div key={cName} className="flex items-center justify-between text-xs">
                          <span className="font-medium text-slate-700">{cName}</span>
                          <StatusBadge status={st} />
                        </div>
                      ))}
                    </div>
                  </div>
                </div>

                {insights && (
                  <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-5">
                    <div className="flex items-start gap-3">
                      <Lightbulb className="mt-0.5 h-5 w-5 shrink-0 text-blue-600" />
                      <div>
                        <h2 className="text-sm font-semibold text-slate-900">{insights.headline}</h2>
                        <p className="mt-1.5 text-sm leading-relaxed text-slate-700">
                          {insights.summary_text}
                        </p>
                      </div>
                    </div>
                  </div>
                )}

                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h2 className="mb-3 text-base font-semibold text-slate-900">
                    Unified Rate Breakdown (Filtered Selection)
                  </h2>
                  <div className="overflow-x-auto">
                    <table className="min-w-full divide-y divide-slate-200 text-sm">
                      <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2.5 text-left">Scope</th>
                          <th className="px-3 py-2.5 text-left">Dimension</th>
                          <th className="px-3 py-2.5 text-left">Category</th>
                          <th className="px-3 py-2.5 text-right">Bookings</th>
                          <th className="px-3 py-2.5 text-right">Completed</th>
                          <th className="px-3 py-2.5 text-right">Cancelled</th>
                          <th className="px-3 py-2.5 text-right">No-Show</th>
                          <th className="px-3 py-2.5 text-right">Cancel Rate</th>
                          <th className="px-3 py-2.5 text-right">No-Show Rate</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {summary.summary_table.map((row, idx) => (
                          <tr key={`${row.scope}-${row.dimension}-${row.category}-${idx}`} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-medium text-slate-900">{row.scope}</td>
                            <td className="px-3 py-2 text-slate-600">{row.dimension}</td>
                            <td className="px-3 py-2 text-slate-700">{row.category}</td>
                            <td className="px-3 py-2 text-right">{row.total_bookings.toLocaleString()}</td>
                            <td className="px-3 py-2 text-right text-emerald-700">
                              {row.completed_bookings.toLocaleString()}
                            </td>
                            <td className="px-3 py-2 text-right text-rose-600">
                              {row.cancelled_bookings.toLocaleString()}
                            </td>
                            <td className="px-3 py-2 text-right text-amber-600">
                              {row.no_show_bookings.toLocaleString()}
                            </td>
                            <td className="px-3 py-2 text-right font-semibold">
                              {row.cancellation_rate_pct.toFixed(2)}%
                            </td>
                            <td className="px-3 py-2 text-right">{row.no_show_rate_pct.toFixed(2)}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            {/* 2. WEATHER IMPACT */}
            {activeTab === "weather" && weatherData && (
              <div className="space-y-6">
                {!weatherData.weather_available ? (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900">
                    <h2 className="font-semibold">Weather Data Unavailable</h2>
                    <p className="mt-1">
                      Historical weather observations could not be matched for the current selection.
                      Weather impact charts are hidden to prevent misleading results.
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <p className="text-xs font-medium text-slate-500">
                          Heavy Rain (&ge;{rainMm}mm) Cancel Rate
                        </p>
                        <p className="mt-1 text-2xl font-bold text-orange-600">
                          {weatherData.rain_comparison.heavy_rain.cancellation_rate_pct.toFixed(2)}%
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                          {weatherData.rain_comparison.heavy_rain.cancelled_bookings} /{" "}
                          {weatherData.rain_comparison.heavy_rain.total_bookings} bookings (
                          {weatherData.rain_comparison.heavy_rain_dates} dates)
                        </p>
                      </div>

                      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <p className="text-xs font-medium text-slate-500">
                          Non-Heavy Rain (&lt;{rainMm}mm) Cancel Rate
                        </p>
                        <p className="mt-1 text-2xl font-bold text-blue-600">
                          {weatherData.rain_comparison.non_heavy_rain.cancellation_rate_pct.toFixed(2)}%
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                          {weatherData.rain_comparison.non_heavy_rain.cancelled_bookings} /{" "}
                          {weatherData.rain_comparison.non_heavy_rain.total_bookings} bookings (
                          {weatherData.rain_comparison.non_heavy_rain_dates} dates)
                        </p>
                      </div>

                      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <p className="text-xs font-medium text-slate-500">Percentage-Point Difference</p>
                        <p className="mt-1 text-2xl font-bold text-slate-900">
                          {weatherData.rain_comparison.percentage_point_diff !== null
                            ? `${weatherData.rain_comparison.percentage_point_diff >= 0 ? "+" : ""}${weatherData.rain_comparison.percentage_point_diff.toFixed(2)} pp`
                            : "N/A"}
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                          Across {weatherData.rain_comparison.distinct_weather_dates} distinct check-in dates
                        </p>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                        <h3 className="mb-4 text-base font-semibold text-slate-900">
                          Heavy Rain vs Non-Heavy Rain Cancellation Rate
                        </h3>
                        <div className="h-72 w-full">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={weatherData.rain_breakdown}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="rain_category" tick={{ fontSize: 12 }} />
                              <YAxis unit="%" tick={{ fontSize: 12 }} />
                              <Tooltip
                                formatter={(val: number) => [`${val.toFixed(2)}%`, "Cancellation Rate"]}
                              />
                              <Bar dataKey="cancellation_rate_pct" radius={[6, 6, 0, 0]} maxBarSize={72}>
                                {weatherData.rain_breakdown.map((entry, index) => (
                                  <Cell
                                    key={`cell-${index}`}
                                    fill={
                                      entry.rain_category?.startsWith("Heavy")
                                        ? "#ea580c"
                                        : "#2563eb"
                                    }
                                  />
                                ))}
                              </Bar>
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      </div>

                      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                        <div className="mb-4 flex items-center gap-2">
                          <Thermometer className="h-4 w-4 text-orange-500" />
                          <h3 className="text-base font-semibold text-slate-900">
                            Temperature Category Cancellation Rate
                          </h3>
                        </div>
                        <div className="h-72 w-full">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={weatherData.temperature_breakdown}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="temp_category" tick={{ fontSize: 11 }} />
                              <YAxis unit="%" tick={{ fontSize: 12 }} />
                              <Tooltip
                                formatter={(val: number) => [`${val.toFixed(2)}%`, "Cancellation Rate"]}
                              />
                              <Bar
                                dataKey="cancellation_rate_pct"
                                fill="#0284c7"
                                radius={[6, 6, 0, 0]}
                                maxBarSize={64}
                              />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    </div>

                    {monthlyWeatherSummary.length > 0 && (
                      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                        <h3 className="mb-4 text-base font-semibold text-slate-900">
                          2024 Monthly Heavy-Rain Days (&ge;{rainMm}mm) &amp; Mean Max Temperature
                        </h3>
                        <div className="h-72 w-full">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={monthlyWeatherSummary}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                              <YAxis yAxisId="left" tick={{ fontSize: 12 }} />
                              <YAxis yAxisId="right" orientation="right" unit="°C" tick={{ fontSize: 12 }} />
                              <Tooltip />
                              <Legend />
                              <Bar
                                yAxisId="left"
                                dataKey="heavyRainDays"
                                name="Heavy-Rain City-Days"
                                fill="#3b82f6"
                                radius={[4, 4, 0, 0]}
                              />
                              <Bar
                                yAxisId="right"
                                dataKey="avgMaxTemp"
                                name="Avg Max Temp (°C)"
                                fill="#f97316"
                                radius={[4, 4, 0, 0]}
                              />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {/* 3. CITY COMPARISON */}
            {activeTab === "cities" && cityData && (
              <div className="space-y-6">
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {cityData.cities.map((c) => (
                    <div key={c.city} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                      <div className="flex items-center justify-between">
                        <h3 className="text-lg font-bold text-slate-900">{c.city}</h3>
                        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                          {c.overall.total_bookings.toLocaleString()} bookings
                        </span>
                      </div>
                      <div className="mt-4 grid grid-cols-3 gap-3 text-sm">
                        <div>
                          <p className="text-xs text-slate-500">Overall Cancel</p>
                          <p className="font-semibold text-rose-600">
                            {c.overall.cancellation_rate_pct.toFixed(2)}%
                          </p>
                        </div>
                        <div>
                          <p className="text-xs text-slate-500">Heavy Rain Cancel</p>
                          <p className="font-semibold text-orange-600">
                            {c.rain_comparison.heavy_rain.cancellation_rate_pct.toFixed(2)}%
                          </p>
                          <p className="text-[11px] text-slate-400">
                            {c.rain_comparison.heavy_rain.cancelled_bookings}/
                            {c.rain_comparison.heavy_rain.total_bookings}
                          </p>
                        </div>
                        <div>
                          <p className="text-xs text-slate-500">Rain Lift (pp)</p>
                          <p className="font-semibold text-slate-900">
                            {c.rain_comparison.percentage_point_diff !== null
                              ? `${c.rain_comparison.percentage_point_diff >= 0 ? "+" : ""}${c.rain_comparison.percentage_point_diff.toFixed(2)} pp`
                              : "N/A"}
                          </p>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="mb-4 text-base font-semibold text-slate-900">
                    Goa vs Manali Cancellation Rate by Weather Category
                  </h3>
                  <div className="h-80 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={cityGroupedChartData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                        <XAxis dataKey="category" tick={{ fontSize: 12 }} />
                        <YAxis unit="%" tick={{ fontSize: 12 }} />
                        <Tooltip formatter={(val: number) => `${val.toFixed(2)}%`} />
                        <Legend />
                        <Bar dataKey="Goa" fill="#2563eb" radius={[6, 6, 0, 0]} />
                        <Bar dataKey="Manali" fill="#16a34a" radius={[6, 6, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="mb-3 text-base font-semibold text-slate-900">
                    City-Specific Dynamic Insights
                  </h3>
                  <div className="space-y-2.5">
                    {cityData.city_insights.map((ci) => (
                      <div
                        key={ci.city}
                        className="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3 text-sm text-slate-700"
                      >
                        <span className="font-semibold text-slate-900">{ci.city}: </span>
                        {ci.insight_text}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {/* 4. BUSINESS INSIGHTS */}
            {activeTab === "insights" && insights && (
              <div className="space-y-6">
                <div className="rounded-xl border border-blue-200 bg-white p-6 shadow-sm">
                  <div className="flex items-start gap-3">
                    <Lightbulb className="mt-1 h-5 w-5 shrink-0 text-blue-600" />
                    <div>
                      <span className="text-xs font-semibold uppercase tracking-wider text-blue-600">
                        Dynamic Finding
                      </span>
                      <h2 className="mt-1 text-lg font-bold text-slate-900">{insights.headline}</h2>
                      <p className="mt-2 text-sm leading-relaxed text-slate-700">
                        {insights.summary_text}
                      </p>
                    </div>
                  </div>
                </div>

                {insights.sample_size_warnings.length > 0 && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-5">
                    <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
                      <AlertTriangle className="h-4 w-4" />
                      Sample-Size Warnings
                    </div>
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-amber-800">
                      {insights.sample_size_warnings.map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="mb-3 text-base font-semibold text-slate-900">
                      Business Implications
                    </h3>
                    <ul className="space-y-2.5 text-sm text-slate-700">
                      {insights.business_implications.map((imp, idx) => (
                        <li key={idx} className="flex items-start gap-2">
                          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                          <span>{imp}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="mb-3 text-base font-semibold text-slate-900">
                      Temperature Category Summary
                    </h3>
                    {insights.temperature_insights.length === 0 ? (
                      <p className="text-sm text-slate-500">No temperature breakdown available.</p>
                    ) : (
                      <div className="space-y-2">
                        {insights.temperature_insights.map((t) => (
                          <div
                            key={t.category}
                            className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-sm"
                          >
                            <span className="font-medium text-slate-800">{t.category}</span>
                            <span className="text-slate-600">
                              <strong>{t.cancellation_rate_pct.toFixed(2)}%</strong> ({t.cancelled_bookings}/
                              {t.total_bookings})
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 bg-slate-100 p-4 text-xs text-slate-700">
                  <div className="flex items-start gap-2">
                    <Info className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" />
                    <div>
                      <span className="font-semibold">Observational-Analysis Limitation: </span>
                      {insights.methodology_note}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 5. DATA EXPLORER */}
            {activeTab === "explorer" && (
              <div className="space-y-4">
                <div className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex flex-1 flex-wrap items-center gap-3">
                    <div className="relative min-w-[220px] flex-1">
                      <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                      <input
                        type="text"
                        value={search}
                        onChange={(e) => {
                          setSearch(e.target.value);
                          setPage(1);
                        }}
                        placeholder="Search booking ID, customer, property..."
                        className="w-full rounded-lg border border-slate-300 py-1.5 pl-9 pr-3 text-sm focus:border-blue-500 focus:outline-none"
                      />
                    </div>

                    <select
                      value={weatherCatFilter}
                      onChange={(e) => {
                        setWeatherCatFilter(e.target.value);
                        setPage(1);
                      }}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
                    >
                      <option value="All">All Weather Categories</option>
                      <option value="Normal">Normal</option>
                      <option value="Heavy Rain">Heavy Rain</option>
                      <option value="Extreme Heat">Extreme Heat</option>
                      <option value="Extreme Cold">Extreme Cold</option>
                      <option value="Missing Weather">Missing Weather</option>
                    </select>
                  </div>

                  <a
                    href={csvDownloadHref}
                    className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-700"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download CSV
                  </a>
                </div>

                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                  <div className="overflow-x-auto">
                    <table className="min-w-full divide-y divide-slate-200 text-xs">
                      <thead className="bg-slate-50 font-semibold uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2.5 text-left">ID</th>
                          <th className="px-3 py-2.5 text-left">City</th>
                          <th className="px-3 py-2.5 text-left">Check-in</th>
                          <th className="px-3 py-2.5 text-left">Segment</th>
                          <th className="px-3 py-2.5 text-left">Channel</th>
                          <th className="px-3 py-2.5 text-left">Loyalty</th>
                          <th className="px-3 py-2.5 text-left">Status</th>
                          <th className="px-3 py-2.5 text-right">Rain (mm)</th>
                          <th className="px-3 py-2.5 text-right">Max Temp</th>
                          <th className="px-3 py-2.5 text-left">Weather</th>
                          <th className="px-3 py-2.5 text-right">Realized Rev</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(bookings?.records || []).map((b) => (
                          <tr key={b.booking_id} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-medium text-slate-900">{b.booking_id}</td>
                            <td className="px-3 py-2">{b.property_city}</td>
                            <td className="px-3 py-2">{b.checkin_date}</td>
                            <td className="px-3 py-2">{b.customer_segment}</td>
                            <td className="px-3 py-2">{b.booking_channel}</td>
                            <td className="px-3 py-2">{b.customer_loyalty_tier}</td>
                            <td className="px-3 py-2">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                  b.booking_status === "Completed"
                                    ? "bg-emerald-50 text-emerald-700"
                                    : b.booking_status === "Cancelled"
                                    ? "bg-rose-50 text-rose-700"
                                    : "bg-amber-50 text-amber-700"
                                }`}
                              >
                                {b.booking_status}
                              </span>
                            </td>
                            <td className="px-3 py-2 text-right">
                              {b.precipitation_sum !== null ? b.precipitation_sum.toFixed(1) : "—"}
                            </td>
                            <td className="px-3 py-2 text-right">
                              {b.temperature_2m_max !== null ? `${b.temperature_2m_max.toFixed(1)}°C` : "—"}
                            </td>
                            <td className="px-3 py-2">{b.weather_category}</td>
                            <td className="px-3 py-2 text-right font-medium">
                              {formatCurrencyINR(b.realized_revenue)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {bookings && (
                    <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
                      <span>
                        Showing page <strong>{bookings.page}</strong> of{" "}
                        <strong>{bookings.total_pages}</strong> ({bookings.total.toLocaleString()}{" "}
                        records)
                      </span>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={page <= 1}
                          onClick={() => setPage((p) => Math.max(1, p - 1))}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50"
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          disabled={page >= bookings.total_pages}
                          onClick={() => setPage((p) => p + 1)}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50"
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* 6. DATA QUALITY & API AUDIT */}
            {activeTab === "audit" && summary && (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="mb-4 flex items-center gap-2">
                    <Database className="h-4 w-4 text-blue-600" />
                    <h3 className="text-base font-semibold text-slate-900">
                      Data Quality &amp; Cleaning Audit
                    </h3>
                  </div>
                  <dl className="divide-y divide-slate-100 text-sm">
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Raw Dataset Count</dt>
                      <dd className="font-semibold">{summary.audit.cleaning_stats.raw_total.toLocaleString()}</dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Excluded: Invalid Stay (checkout &le; checkin)</dt>
                      <dd className="font-medium text-rose-600">
                        {summary.audit.cleaning_stats.excluded_invalid_stay.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Excluded: Booking Before Signup</dt>
                      <dd className="font-medium text-rose-600">
                        {summary.audit.cleaning_stats.excluded_before_signup.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Excluded: Zero or Invalid Rooms</dt>
                      <dd className="font-medium text-rose-600">
                        {summary.audit.cleaning_stats.excluded_zero_or_invalid_rooms.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Excluded: Invalid Dates</dt>
                      <dd className="font-medium text-rose-600">
                        {summary.audit.cleaning_stats.excluded_invalid_dates.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Cleaned All-Cities Records</dt>
                      <dd className="font-semibold">{summary.audit.cleaning_stats.clean_total.toLocaleString()}</dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Cleaned Goa &amp; Manali 2024 Scope</dt>
                      <dd className="font-bold text-blue-600">
                        {summary.audit.cleaning_stats.clean_scope_count.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Preserved Literal &apos;None&apos; Loyalty Tier</dt>
                      <dd className="font-semibold text-emerald-700">
                        {summary.audit.cleaning_stats.loyalty_none_count.toLocaleString()}
                      </dd>
                    </div>
                  </dl>
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="mb-4 flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-emerald-600" />
                    <h3 className="text-base font-semibold text-slate-900">
                      Open-Meteo API &amp; Left-Join Validation
                    </h3>
                  </div>
                  <dl className="divide-y divide-slate-100 text-sm">
                    {Object.entries(summary.audit.fetch_status).map(([cName, st]) => (
                      <div key={cName} className="flex items-center justify-between py-2">
                        <dt className="text-slate-600">API Fetch Status ({cName})</dt>
                        <dd>
                          <StatusBadge status={st} />
                        </dd>
                      </div>
                    ))}
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Rows Before Merge</dt>
                      <dd className="font-semibold">
                        {summary.audit.merge_validation.rows_before_merge.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Rows After Left Join</dt>
                      <dd className="font-semibold">
                        {summary.audit.merge_validation.rows_after_merge.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Row Count Preserved</dt>
                      <dd className="font-semibold text-emerald-700">
                        {summary.audit.merge_validation.row_count_preserved ? "Yes (Exact Match)" : "No"}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Duplicate Weather Records Found</dt>
                      <dd className="font-semibold">
                        {summary.audit.merge_validation.duplicate_weather_records_found}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Bookings With Weather</dt>
                      <dd className="font-semibold text-emerald-700">
                        {summary.audit.merge_validation.bookings_with_weather.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex justify-between py-2">
                      <dt className="text-slate-600">Missing Weather Records</dt>
                      <dd className="font-semibold text-amber-700">
                        {summary.audit.merge_validation.bookings_missing_weather.toLocaleString()}
                      </dd>
                    </div>
                  </dl>
                </div>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
