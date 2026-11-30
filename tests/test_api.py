import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import app  # noqa: E402


class TestFastAPIBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_health_endpoint(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["dataset_loaded"])
        self.assertEqual(data["raw_records"], 12000)
        self.assertEqual(data["cleaned_scope_records"], 1561)

    def test_summary_baseline_metrics(self):
        res = self.client.get("/api/summary")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        ov = data["overview"]
        self.assertEqual(ov["total_bookings"], 1561)
        self.assertEqual(ov["cancelled_bookings"], 376)
        self.assertEqual(ov["completed_bookings"], 1146)
        self.assertEqual(ov["no_show_bookings"], 39)
        self.assertEqual(ov["cancellation_rate_pct"], 24.09)
        self.assertTrue(data["audit"]["merge_validation"]["row_count_preserved"])

    def test_weather_analysis_and_city_comparison(self):
        w_res = self.client.get("/api/weather-analysis")
        self.assertEqual(w_res.status_code, 200)
        w_data = w_res.json()
        self.assertTrue(w_data["weather_available"])
        self.assertGreater(len(w_data["rain_breakdown"]), 0)
        self.assertGreater(len(w_data["temperature_breakdown"]), 0)

        c_res = self.client.get("/api/city-comparison")
        self.assertEqual(c_res.status_code, 200)
        c_data = c_res.json()
        cities = {c["city"]: c for c in c_data["cities"]}
        self.assertIn("Goa", cities)
        self.assertIn("Manali", cities)
        self.assertEqual(cities["Goa"]["rain_comparison"]["heavy_rain"]["cancelled_bookings"], 55)
        self.assertEqual(cities["Goa"]["rain_comparison"]["heavy_rain"]["total_bookings"], 141)
        self.assertEqual(cities["Goa"]["rain_comparison"]["heavy_rain"]["cancellation_rate_pct"], 39.01)
        self.assertEqual(cities["Goa"]["rain_comparison"]["percentage_point_diff"], 15.42)
        self.assertEqual(cities["Manali"]["rain_comparison"]["heavy_rain"]["cancelled_bookings"], 21)
        self.assertEqual(cities["Manali"]["rain_comparison"]["heavy_rain"]["total_bookings"], 80)
        self.assertEqual(cities["Manali"]["rain_comparison"]["heavy_rain"]["cancellation_rate_pct"], 26.25)

    def test_insights_and_validation(self):
        res = self.client.get("/api/insights", params={"city": "Goa"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["weather_available"])
        self.assertIn("55/141", data["summary_text"])
        self.assertIn("causation", data["methodology_note"].lower())

        bad_res = self.client.get("/api/summary", params={"cold_c": 40, "heat_c": 30})
        self.assertEqual(bad_res.status_code, 422)

    def test_bookings_pagination_and_csv_export(self):
        res = self.client.get("/api/bookings", params={"city": "Goa", "page": 1, "page_size": 10})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 866)
        self.assertEqual(len(data["records"]), 10)

        csv_res = self.client.get("/api/bookings", params={"city": "Manali", "format": "csv"})
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("text/csv", csv_res.headers.get("content-type", ""))
        self.assertIn("booking_id,customer_id", csv_res.text)

    def test_safe_refresh_endpoint(self):
        res = self.client.post("/api/refresh", json={"force": False})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "verified_cache")
        self.assertFalse(data["force_used"])
        self.assertEqual(data["cleaned_scope_records"], 1561)


if __name__ == "__main__":
    unittest.main(verbosity=2)
