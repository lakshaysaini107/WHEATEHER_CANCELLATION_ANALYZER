"""Streamlit Dashboard for TravClan Weather-Cancellation Analyzer."""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import pandas as pd
import seaborn as sns
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR / "src"))

import weather_analyzer as wa  # noqa: E402

st.set_page_config(
    page_title="TravClan Weather-Cancellation Analyzer",
    page_icon="🌦️",
    layout="wide",
)


@st.cache_data(show_spinner="Loading bookings and fetching Open-Meteo 2024 weather...")
def load_pipeline_data() -> tuple[pd.DataFrame, pd.DataFrame, dict, dict, dict]:
    """Run cleaning, Open-Meteo API fetch, and left-join merge once and cache."""
    data_path = ROOT_DIR / "data" / "hotel_bookings.csv"
    bookings_df, cleaning_stats = wa.load_and_clean_bookings(data_path)
    weather_df, fetch_status = wa.fetch_weather_for_bookings(bookings_df)
    merged_df, merge_validation = wa.merge_bookings_with_weather(bookings_df, weather_df)
    return merged_df, weather_df, cleaning_stats, fetch_status, merge_validation


def apply_custom_thresholds(
    df: pd.DataFrame, rain_mm: float, heat_c: float, cold_c: float
) -> pd.DataFrame:
    """Classify weather using interactive sidebar thresholds."""
    out = df.copy()
    has_w = out["precipitation_sum"].notna() & out["temperature_2m_max"].notna()

    out["rain_category"] = "Missing Weather"
    out.loc[has_w & (out["precipitation_sum"] >= rain_mm), "rain_category"] = (
        f"Heavy Rain (>={rain_mm:.0f}mm)"
    )
    out.loc[has_w & (out["precipitation_sum"] < rain_mm), "rain_category"] = (
        f"Non-Heavy Rain (<{rain_mm:.0f}mm)"
    )

    out["temp_category"] = "Missing Weather"
    out.loc[has_w & (out["temperature_2m_max"] >= heat_c), "temp_category"] = (
        f"Extreme Heat (>={heat_c:.0f}C)"
    )
    out.loc[has_w & (out["temperature_2m_max"] <= cold_c), "temp_category"] = (
        f"Extreme Cold (<={cold_c:.0f}C)"
    )
    out.loc[
        has_w & (out["temperature_2m_max"] > cold_c) & (out["temperature_2m_max"] < heat_c),
        "temp_category",
    ] = f"Normal Temp ({cold_c:.0f}-{heat_c:.0f}C)"

    out["weather_category"] = "Missing Weather"
    out.loc[has_w, "weather_category"] = "Normal"
    out.loc[has_w & (out["temperature_2m_max"] <= cold_c), "weather_category"] = "Extreme Cold"
    out.loc[has_w & (out["temperature_2m_max"] >= heat_c), "weather_category"] = "Extreme Heat"
    out.loc[has_w & (out["precipitation_sum"] >= rain_mm), "weather_category"] = "Heavy Rain"
    return out


def main() -> None:
    st.title("🌦️ TravClan Weather-Cancellation Analyzer (2024)")
    st.caption(
        "Observational analysis of Goa & Manali 2024 hotel bookings merged with Open-Meteo ERA5 historical weather."
    )

    merged_df, weather_df, cleaning_stats, fetch_status, merge_validation = load_pipeline_data()

    # Sidebar controls
    st.sidebar.header("Filters & Analytical Thresholds")
    city_options = ["All Cities", "Goa", "Manali"]
    selected_city = st.sidebar.selectbox("Property City", city_options, index=0)

    segments = ["All Segments"] + sorted(merged_df["customer_segment"].unique().tolist())
    selected_segment = st.sidebar.selectbox("Customer Segment", segments, index=0)

    channels = ["All Channels"] + sorted(merged_df["booking_channel"].unique().tolist())
    selected_channel = st.sidebar.selectbox("Booking Channel", channels, index=0)

    st.sidebar.divider()
    st.sidebar.subheader("Weather Thresholds (Analytical)")
    rain_mm = st.sidebar.slider("Heavy Rain (>= mm/day)", 5.0, 50.0, wa.HEAVY_RAIN_MM, 1.0)
    heat_c = st.sidebar.slider("Extreme Heat (>= °C)", 28.0, 42.0, wa.EXTREME_HEAT_C, 1.0)
    cold_c = st.sidebar.slider("Extreme Cold (<= °C)", 0.0, 15.0, wa.EXTREME_COLD_C, 1.0)

    filtered = apply_custom_thresholds(merged_df, rain_mm, heat_c, cold_c)
    if selected_city != "All Cities":
        filtered = filtered[filtered["property_city"] == selected_city]
    if selected_segment != "All Segments":
        filtered = filtered[filtered["customer_segment"] == selected_segment]
    if selected_channel != "All Channels":
        filtered = filtered[filtered["booking_channel"] == selected_channel]

    # Top KPI row
    total = len(filtered)
    cancelled = int((filtered["booking_status"] == "Cancelled").sum())
    no_show = int((filtered["booking_status"] == "No-Show").sum())
    cancel_rate = (cancelled / total * 100) if total else 0.0
    no_show_rate = (no_show / total * 100) if total else 0.0
    realized_rev = float(filtered["realized_revenue"].sum())

    valid_w = filtered[filtered["weather_category"] != "Missing Weather"]
    heavy = valid_w[valid_w["precipitation_sum"] >= rain_mm]
    non_heavy = valid_w[valid_w["precipitation_sum"] < rain_mm]
    heavy_rate = (
        (heavy["booking_status"] == "Cancelled").mean() * 100 if len(heavy) else 0.0
    )
    non_heavy_rate = (
        (non_heavy["booking_status"] == "Cancelled").mean() * 100 if len(non_heavy) else 0.0
    )
    rain_lift_pp = heavy_rate - non_heavy_rate

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Bookings", f"{total:,}")
    c2.metric("Cancellation Rate", f"{cancel_rate:.2f}%", f"{cancelled:,} cancelled", delta_color="off")
    c3.metric("No-Show Rate", f"{no_show_rate:.2f}%", f"{no_show:,} no-shows", delta_color="off")
    c4.metric(
        "Heavy Rain Cancel Lift",
        f"{rain_lift_pp:+.2f} pp",
        f"{heavy_rate:.1f}% (n={len(heavy)}) vs {non_heavy_rate:.1f}% (n={len(non_heavy)})",
        delta_color="off",
    )
    c5.metric("Realized Revenue", f"₹{realized_rev:,.0f}", "Completed stays only", delta_color="off")

    tab1, tab2, tab3, tab4 = st.tabs(
        ["📊 Summary & Insight", "🌧️ Weather vs Cancellations", "🌡️ Weather Patterns", "📋 Data Explorer"]
    )

    with tab1:
        st.subheader("Key Business Insight (2024 Baseline)")
        st.info(
            "In Goa during 2024, heavy-rain check-in days (>=20 mm/day) are associated with a **39.01%** "
            "cancellation rate (55/141 bookings), which is **15.42 percentage points higher** than on "
            "non-heavy-rain days (23.59%, 171/725 bookings), whereas in Manali the difference between "
            "heavy-rain (26.25%, 21/80) and non-heavy-rain days (20.98%, 129/615) is a smaller **5.27 "
            "percentage points**. Notably, extreme-heat days (>=35°C) in Goa show a lower cancellation "
            "rate (20.65%, 57/276) than normal-temperature days (28.64%, 169/590), indicating that heavy "
            "monsoon rainfall—rather than high temperature—is the primary weather condition associated with "
            "elevated cancellations. For a hotel-booking platform, this quantified gap supports targeting "
            "flexible rebooking nudges and weather-linked cancellation protection specifically toward Goa "
            "monsoon check-in dates."
        )

        st.subheader("Rate Breakdown (Filtered Selection)")
        summary_df = wa.build_summary_table(filtered)
        st.dataframe(summary_df, use_container_width=True, hide_index=True)

        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown("**Data Cleaning Audit**")
            st.json(cleaning_stats)
        with col_b:
            st.markdown("**API & Left-Join Merge Validation**")
            st.json({"api_fetch_status": fetch_status, "merge_validation": merge_validation})

    with tab2:
        if valid_w.empty:
            st.warning("No weather-matched bookings in the current filter selection.")
        else:
            col_l, col_r = st.columns(2)
            with col_l:
                rain_stats = wa.compute_rate_metrics(valid_w, ["rain_category"])
                fig1, ax1 = plt.subplots(figsize=(6.5, 4.5))
                bars = ax1.bar(
                    rain_stats["rain_category"],
                    rain_stats["cancellation_rate_pct"],
                    color=["#DD8452", "#4C72B0"][: len(rain_stats)],
                    width=0.5,
                )
                for bar, (_, row) in zip(bars, rain_stats.iterrows()):
                    ax1.text(
                        bar.get_x() + bar.get_width() / 2,
                        bar.get_height() + 0.5,
                        f"{row['cancellation_rate_pct']:.1f}%\n(n={int(row['total_bookings'])})",
                        ha="center",
                        va="bottom",
                        fontweight="bold",
                    )
                ax1.set_title("Cancellation Rate by Rain Category")
                ax1.set_ylabel("Cancellation Rate (%)")
                ax1.set_ylim(0, max(rain_stats["cancellation_rate_pct"].max() * 1.25, 10))
                ax1.yaxis.set_major_formatter(mtick.PercentFormatter())
                st.pyplot(fig1)
                plt.close(fig1)

            with col_r:
                city_stats = wa.compute_rate_metrics(valid_w, ["property_city", "weather_category"])
                fig2, ax2 = plt.subplots(figsize=(6.5, 4.5))
                sns.barplot(
                    data=city_stats,
                    x="weather_category",
                    y="cancellation_rate_pct",
                    hue="property_city",
                    ax=ax2,
                )
                ax2.set_title("Cancellation Rate by City & Weather Category")
                ax2.set_ylabel("Cancellation Rate (%)")
                ax2.set_xlabel("Combined Weather Category")
                ax2.yaxis.set_major_formatter(mtick.PercentFormatter())
                st.pyplot(fig2)
                plt.close(fig2)

    with tab3:
        if weather_df.empty:
            st.warning("Historical weather data is unavailable.")
        else:
            w_view = (
                weather_df
                if selected_city == "All Cities"
                else weather_df[weather_df["property_city"] == selected_city]
            )
            fig3, axes = plt.subplots(1, 2, figsize=(12, 4.5))
            sns.histplot(
                data=w_view, x="precipitation_sum", hue="property_city", bins=30, element="step", ax=axes[0]
            )
            axes[0].axvline(rain_mm, color="red", linestyle="--", label=f"{rain_mm:.0f}mm")
            axes[0].set_title("Daily Precipitation Distribution (2024)")
            axes[0].set_xlabel("Precipitation (mm)")

            sns.histplot(
                data=w_view,
                x="temperature_2m_max",
                hue="property_city",
                bins=30,
                kde=True,
                element="step",
                ax=axes[1],
            )
            axes[1].axvline(cold_c, color="blue", linestyle="--")
            axes[1].axvline(heat_c, color="orange", linestyle="--")
            axes[1].set_title("Daily Max Temperature Distribution (2024)")
            axes[1].set_xlabel("Max Temperature (°C)")
            plt.tight_layout()
            st.pyplot(fig3)
            plt.close(fig3)

    with tab4:
        st.subheader("Enriched Booking Records")
        csv_bytes = filtered.to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download Filtered CSV",
            data=csv_bytes,
            file_name="filtered_weather_bookings.csv",
            mime="text/csv",
        )
        st.dataframe(filtered.head(500), use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
