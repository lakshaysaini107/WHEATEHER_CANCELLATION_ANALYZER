import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import weather_analyzer as wa


class TestWeatherAnalyzer(unittest.TestCase):
    def test_cleaning_rules_and_none_loyalty(self):
        csv_path = Path(__file__).resolve().parent.parent / "data" / "hotel_bookings.csv"
        scoped_df, stats = wa.load_and_clean_bookings(csv_path)

        self.assertEqual(stats["raw_total"], 12000)
        self.assertEqual(stats["clean_scope_count"], len(scoped_df))
        self.assertEqual(len(scoped_df), 1561)
        # Literal 'None' must be preserved, not converted to NaN
        self.assertGreater(stats["loyalty_none_count"], 0)
        self.assertEqual(scoped_df["customer_loyalty_tier"].isna().sum(), 0)
        # Cancelled and No-Show bookings must remain in dataset, with 0 realized revenue
        self.assertEqual((scoped_df["booking_status"] == "Cancelled").sum(), 376)
        self.assertEqual((scoped_df["booking_status"] == "Completed").sum(), 1146)
        self.assertEqual((scoped_df["booking_status"] == "No-Show").sum(), 39)
        non_completed = scoped_df[scoped_df["booking_status"] != "Completed"]
        self.assertTrue((non_completed["realized_revenue"] == 0.0).all())
        # No invalid stays, pre-signup bookings, or zero-room records remain
        self.assertTrue((scoped_df["checkout_date"] > scoped_df["checkin_date"]).all())
        self.assertTrue((scoped_df["booking_date"] >= scoped_df["customer_signup_date"]).all())
        self.assertTrue((scoped_df["num_rooms"] > 0).all())

    def test_api_success_and_validation(self):
        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {
            "daily": {
                "time": ["2024-07-10", "2024-07-11"],
                "precipitation_sum": [25.4, 0.0],
                "temperature_2m_max": [29.1, 31.5],
            }
        }
        mock_session.get.return_value = mock_resp
        status_out: dict[str, str] = {}

        df = wa.fetch_city_weather(
            "Goa",
            15.2993,
            74.1240,
            "2024-07-10",
            "2024-07-11",
            session=mock_session,
            backoff_seconds=0.0,
            status_out=status_out,
        )
        self.assertEqual(len(df), 2)
        self.assertEqual(status_out["status"], "success (2 days)")
        self.assertEqual(df.iloc[0]["precipitation_sum"], 25.4)

    def test_api_failure_handling_does_not_crash(self):
        mock_session = MagicMock()
        mock_session.get.side_effect = requests.exceptions.Timeout("Timed out")
        status_timeout: dict[str, str] = {}
        df_timeout = wa.fetch_city_weather(
            "Goa",
            15.2993,
            74.1240,
            "2024-01-01",
            "2024-01-05",
            session=mock_session,
            max_retries=2,
            backoff_seconds=0.0,
            status_out=status_timeout,
        )
        self.assertTrue(df_timeout.empty)
        self.assertEqual(mock_session.get.call_count, 2)
        self.assertEqual(status_timeout["status"], "failed: timeout")

        mock_resp = MagicMock()
        err_resp = MagicMock()
        err_resp.status_code = 500
        http_err = requests.exceptions.HTTPError("500 Server Error", response=err_resp)
        mock_resp.raise_for_status.side_effect = http_err
        mock_session.get.side_effect = None
        mock_session.get.return_value = mock_resp
        status_http: dict[str, str] = {}
        df_http = wa.fetch_city_weather(
            "Manali",
            32.2432,
            77.1892,
            "2024-01-01",
            "2024-01-05",
            session=mock_session,
            max_retries=2,
            backoff_seconds=0.0,
            status_out=status_http,
        )
        self.assertTrue(df_http.empty)
        self.assertEqual(status_http["status"], "failed: HTTP 500")

        mock_resp_bad_json = MagicMock()
        mock_resp_bad_json.raise_for_status.return_value = None
        mock_resp_bad_json.json.side_effect = ValueError("Invalid JSON")
        mock_session.get.return_value = mock_resp_bad_json
        status_json: dict[str, str] = {}
        df_json = wa.fetch_city_weather(
            "Goa",
            15.2993,
            74.1240,
            "2024-01-01",
            "2024-01-05",
            session=mock_session,
            backoff_seconds=0.0,
            status_out=status_json,
        )
        self.assertTrue(df_json.empty)
        self.assertEqual(status_json["status"], "failed: invalid JSON")

    def test_empty_and_missing_weather_values(self):
        mock_session = MagicMock()

        # Empty weather response
        mock_empty = MagicMock()
        mock_empty.raise_for_status.return_value = None
        mock_empty.json.return_value = {
            "daily": {"time": [], "precipitation_sum": [], "temperature_2m_max": []}
        }
        mock_session.get.return_value = mock_empty
        status_empty: dict[str, str] = {}
        df_empty = wa.fetch_city_weather(
            "Goa",
            15.2993,
            74.1240,
            "2024-01-01",
            "2024-01-05",
            session=mock_session,
            backoff_seconds=0.0,
            status_out=status_empty,
        )
        self.assertTrue(df_empty.empty)
        self.assertEqual(status_empty["status"], "failed: empty weather response")

        # Null values inside daily arrays should not crash and should be marked Missing Weather on merge
        mock_nulls = MagicMock()
        mock_nulls.raise_for_status.return_value = None
        mock_nulls.json.return_value = {
            "daily": {
                "time": ["2024-07-10"],
                "precipitation_sum": [None],
                "temperature_2m_max": [30.0],
            }
        }
        mock_session.get.return_value = mock_nulls
        df_nulls = wa.fetch_city_weather(
            "Goa", 15.2993, 74.1240, "2024-07-10", "2024-07-10", session=mock_session, backoff_seconds=0.0
        )
        self.assertEqual(len(df_nulls), 1)
        bookings = pd.DataFrame(
            {
                "booking_id": [1],
                "property_city": ["Goa"],
                "checkin_date": pd.to_datetime(["2024-07-10"]),
                "booking_status": ["Cancelled"],
                "realized_revenue": [0.0],
            }
        )
        merged, val = wa.merge_bookings_with_weather(bookings, df_nulls)
        self.assertEqual(val["rows_after_merge"], 1)
        self.assertEqual(val["bookings_missing_weather"], 1)
        classified = wa.classify_weather(merged)
        self.assertEqual(classified.iloc[0]["weather_category"], "Missing Weather")

    def test_merge_integrity_and_missing_weather(self):
        bookings = pd.DataFrame(
            {
                "booking_id": [1, 2, 3, 4],
                "property_city": ["Goa", "Goa", "Manali", "Manali"],
                "checkin_date": pd.to_datetime(
                    ["2024-07-10", "2024-07-11", "2024-01-15", "2024-01-16"]
                ),
                "booking_status": ["Cancelled", "Completed", "No-Show", "Completed"],
                "realized_revenue": [0.0, 5000.0, 0.0, 4000.0],
            }
        )
        # Weather has a duplicate row for Goa 2024-07-10 and is missing Manali 2024-01-16
        weather = pd.DataFrame(
            {
                "property_city": ["Goa", "Goa", "Goa", "Manali"],
                "weather_date": pd.to_datetime(
                    ["2024-07-10", "2024-07-10", "2024-07-11", "2024-01-15"]
                ),
                "precipitation_sum": [25.0, 25.0, 0.0, 2.0],
                "temperature_2m_max": [29.0, 29.0, 31.0, 4.0],
            }
        )

        merged, val = wa.merge_bookings_with_weather(bookings, weather)
        self.assertEqual(val["rows_before_merge"], 4)
        self.assertEqual(val["rows_after_merge"], 4)
        self.assertTrue(val["row_count_preserved"])
        self.assertEqual(val["duplicate_weather_records_found"], 1)
        self.assertEqual(val["bookings_with_weather"], 3)
        self.assertEqual(val["bookings_missing_weather"], 1)

        classified = wa.classify_weather(merged)
        summary = wa.build_summary_table(classified)

        # Overall Combined should include all 4 bookings: 1 Cancelled (25.0%), 1 No-Show (25.0%)
        overall = summary[
            (summary["scope"] == "Combined") & (summary["dimension"] == "Overall")
        ].iloc[0]
        self.assertEqual(overall["total_bookings"], 4)
        self.assertEqual(overall["cancelled_bookings"], 1)
        self.assertEqual(overall["no_show_bookings"], 1)
        self.assertEqual(overall["cancellation_rate_pct"], 25.0)
        self.assertEqual(overall["no_show_rate_pct"], 25.0)

        # Weather comparisons should exclude the 1 missing-weather booking (3 total)
        rain_rows = summary[
            (summary["scope"] == "Combined") & (summary["dimension"] == "Rain Category")
        ]
        self.assertEqual(rain_rows["total_bookings"].sum(), 3)

    def test_dynamic_insights_and_missing_weather_message(self):
        bookings = pd.DataFrame(
            {
                "booking_id": [1, 2, 3, 4],
                "property_city": ["Goa", "Goa", "Manali", "Manali"],
                "checkin_date": pd.to_datetime(
                    ["2024-07-10", "2024-07-11", "2024-01-15", "2024-01-16"]
                ),
                "booking_status": ["Cancelled", "Completed", "No-Show", "Completed"],
                "realized_revenue": [0.0, 5000.0, 0.0, 4000.0],
            }
        )
        # Case 1: No weather available
        merged_empty, _ = wa.merge_bookings_with_weather(bookings, wa._empty_weather_df())
        classified_empty = wa.classify_weather(merged_empty)
        insights_empty = wa.compute_dynamic_insights(classified_empty)
        self.assertFalse(insights_empty["weather_available"])
        self.assertIn("unavailable", insights_empty["summary_text"].lower())

        # Case 2: Weather available with small sample warning
        weather = pd.DataFrame(
            {
                "property_city": ["Goa", "Goa", "Manali", "Manali"],
                "weather_date": pd.to_datetime(
                    ["2024-07-10", "2024-07-11", "2024-01-15", "2024-01-16"]
                ),
                "precipitation_sum": [30.0, 0.0, 25.0, 0.0],
                "temperature_2m_max": [28.0, 31.0, 12.0, 14.0],
            }
        )
        merged, _ = wa.merge_bookings_with_weather(bookings, weather)
        classified = wa.classify_weather(merged)
        insights = wa.compute_dynamic_insights(classified)
        self.assertTrue(insights["weather_available"])
        self.assertIn("1/2", insights["summary_text"])
        self.assertTrue(any("Small sample size" in w for w in insights["sample_size_warnings"]))
        self.assertIn("causation", insights["methodology_note"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
