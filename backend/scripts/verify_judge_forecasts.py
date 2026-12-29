"""Offline regressions for visitor forecasts and departure-date results."""
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.repositories.congestion_repo import ForecastPoint, ForecastResult, SpotForecastRecord
from app.services import congestion_service as congestion, outlook_service as outlook
from app.services.spot_detail_service import _visit_tip
from app.util.time import now_kst


class ForecastChecks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = now_kst()
        self.today = self.now.date()
        self.points = [ForecastPoint((self.today + timedelta(days=i)).isoformat(), 98 - i)
                       for i in range(19)]
        self.source = ForecastResult([SpotForecastRecord("광장시장", self.points)], None, self.now)
        self.repo = SimpleNamespace(get_forecast=AsyncMock(return_value=self.source))

    async def test_detail_matches_forecast_and_skips_gaps(self):
        spot = SimpleNamespace(region_code="11110", name="광장시장")
        for count in (17, 16):
            tip = await _visit_tip(spot, self.repo)
            forecast = congestion.build_forecast_response("11110", None, spot.name,
                            congestion.FORECAST_DAYS_DEFAULT, self.source).spots[0]
            self.assertEqual(tip.daily, forecast.daily)
            self.assertEqual(tip.days, count)
            self.assertEqual(tip.best_day, tip.daily[-1])
            self.assertEqual(tip.worst_day, tip.daily[0])
            self.assertEqual(tip.best_day.level, "high")
            self.points.pop(2)

    async def test_thresholds(self):
        for value, level in [(39.9, "low"), (40, "mid"), (69.99, "mid"), (70, "high")]:
            self.points[0].rate = value
            result = await outlook._congestion_for("11110", self.today, self.repo)
            self.assertEqual((result.index, result.level), (value, level))

    async def test_weather_missing_today_is_not_out_of_range(self):
        with patch.object(outlook.kma_weather_client, "fetch_course_weather_for_date",
                          AsyncMock(return_value=None)):
            current = await outlook._weather_for("11110", self.today, 0)
            later = await outlook._weather_for("11110", self.today + timedelta(days=5), 5)
            self.assertFalse(current.available)
            self.assertIn("오늘", current.notice)
            self.assertEqual(later.notice, outlook.NOTICE_WEATHER_OUT_OF_RANGE)

    async def test_missing_routes_recover_without_waiting_a_day(self):
        from app.services import course_service as course
        cache = SimpleNamespace(get=AsyncMock(return_value=None), set=AsyncMock())
        a = SimpleNamespace(lat=37.56, lng=126.98)
        b = SimpleNamespace(lat=37.57, lng=126.99)
        route = dict(minutes=10, meters=700, path=[[a.lng, a.lat], [b.lng, b.lat]])
        for walk, car, limit in [(None, None, 60), (route, None, 300), (route, route, 86400)]:
            with patch.object(course.tmap_client, "fetch_pedestrian_route", AsyncMock(return_value=walk)), (
                patch.object(course.tmap_client, "fetch_car_route", AsyncMock(return_value=car))
            ):
                leg = await course._leg_between(a, b, cache)
            self.assertEqual(bool(leg.path), bool(walk))
            self.assertEqual(cache.set.await_args.args[-1], min(limit, course.settings.tmap_cache_ttl_sec))

    async def test_incomplete_data_short_cache(self):
        cache = SimpleNamespace(get=AsyncMock(return_value=None), set=AsyncMock())
        with patch.object(outlook.kma_weather_client, "fetch_course_weather_for_date",
                          AsyncMock(return_value=None)):
            result = await outlook.build_outlook("11110", self.today.isoformat(), self.repo, cache)
        self.assertTrue(result.congestion.available)
        self.assertFalse(result.weather.available)
        self.assertEqual(cache.set.await_args.args[-1], 120)


if __name__ == "__main__":
    unittest.main()
