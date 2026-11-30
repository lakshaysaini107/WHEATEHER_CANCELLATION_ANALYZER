export interface RateAggregate {
  total_bookings: number;
  completed_bookings: number;
  cancelled_bookings: number;
  no_show_bookings: number;
  cancellation_rate_pct: number;
  no_show_rate_pct: number;
}

export interface RainComparison {
  weather_available: boolean;
  bookings_with_weather: number;
  distinct_weather_dates: number;
  heavy_rain: RateAggregate;
  non_heavy_rain: RateAggregate;
  heavy_rain_dates: number;
  non_heavy_rain_dates: number;
  percentage_point_diff: number | null;
}

export interface OverviewMetrics extends RateAggregate {
  realized_revenue: number;
  bookings_with_weather: number;
  bookings_missing_weather: number;
  weather_coverage_pct: number;
  distinct_weather_dates: number;
  rain_comparison: RainComparison;
}

export interface CleaningStats {
  raw_total: number;
  excluded_invalid_stay: number;
  excluded_before_signup: number;
  excluded_zero_or_invalid_rooms: number;
  excluded_invalid_dates: number;
  total_excluded: number;
  clean_total: number;
  raw_scope_count: number;
  clean_scope_count: number;
  loyalty_none_count: number;
}

export interface MergeValidation {
  rows_before_merge: number;
  rows_after_merge: number;
  row_count_preserved: boolean;
  duplicate_weather_records_found: number;
  bookings_with_weather: number;
  bookings_missing_weather: number;
}

export interface SummaryRow extends RateAggregate {
  scope: string;
  dimension: string;
  category: string;
}

export interface SummaryResponse {
  overview: OverviewMetrics;
  filters: {
    cities: string[];
    segments: string[];
    channels: string[];
  };
  thresholds: {
    rain_mm: number;
    heat_c: number;
    cold_c: number;
  };
  audit: {
    cleaning_stats: CleaningStats;
    fetch_status: Record<string, string>;
    merge_validation: MergeValidation;
  };
  summary_table: SummaryRow[];
}

export interface BreakdownRow extends RateAggregate {
  rain_category?: string;
  temp_category?: string;
  weather_category?: string;
}

export interface DailyWeatherRow {
  property_city: string;
  weather_date: string;
  precipitation_sum: number | null;
  temperature_2m_max: number | null;
}

export interface WeatherAnalysisResponse {
  weather_available: boolean;
  fetch_status: Record<string, string>;
  thresholds: {
    rain_mm: number;
    heat_c: number;
    cold_c: number;
  };
  rain_comparison: RainComparison;
  rain_breakdown: BreakdownRow[];
  temperature_breakdown: BreakdownRow[];
  combined_breakdown: BreakdownRow[];
  daily_weather: DailyWeatherRow[];
}

export interface CityMetric {
  city: string;
  overall: RateAggregate;
  realized_revenue: number;
  rain_comparison: RainComparison;
  temperature_breakdown: BreakdownRow[];
  weather_breakdown: BreakdownRow[];
}

export interface CityInsight {
  city: string;
  total_bookings: number;
  cancellation_rate_pct: number;
  heavy_rain_cancel_rate_pct: number;
  non_heavy_rain_cancel_rate_pct: number;
  percentage_point_diff: number | null;
  distinct_weather_dates: number;
  insight_text: string;
}

export interface CityComparisonResponse {
  fetch_status: Record<string, string>;
  thresholds: {
    rain_mm: number;
    heat_c: number;
    cold_c: number;
  };
  cities: CityMetric[];
  city_insights: CityInsight[];
}

export interface TempInsight {
  category: string;
  total_bookings: number;
  cancelled_bookings: number;
  cancellation_rate_pct: number;
  no_show_rate_pct: number;
}

export interface InsightsResponse {
  weather_available: boolean;
  headline: string;
  summary_text: string;
  city_insights: CityInsight[];
  temperature_insights: TempInsight[];
  business_implications: string[];
  sample_size_warnings: string[];
  methodology_note: string;
}

export interface BookingRecord {
  booking_id: number;
  customer_name: string;
  customer_segment: string;
  customer_loyalty_tier: string;
  property_name: string;
  property_city: string;
  checkin_date: string;
  checkout_date: string;
  booking_channel: string;
  booking_status: string;
  total_amount: number;
  realized_revenue: number;
  precipitation_sum: number | null;
  temperature_2m_max: number | null;
  rain_category: string;
  temp_category: string;
  weather_category: string;
}

export interface BookingsResponse {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  records: BookingRecord[];
}

export interface RefreshResponse {
  status: string;
  force_used: boolean;
  cleaned_scope_records: number;
  weather_available: boolean;
  cleaning_stats: CleaningStats;
  fetch_status: Record<string, string>;
  merge_validation: MergeValidation;
  last_refreshed_epoch: number;
}
