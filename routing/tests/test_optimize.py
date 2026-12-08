from types import SimpleNamespace

from django.test import SimpleTestCase

from routing.services.optimize import FuelPlanError, plan_fuel_stops
from routing.services.stations import RouteStation


def _rs(mile: float, price: float, opis_id: int = 1) -> RouteStation:
    station = SimpleNamespace(
        opis_id=opis_id,
        name=f"S{opis_id}",
        address="",
        city="X",
        state="TX",
        lat=0.0,
        lng=0.0,
        retail_price=price,
    )
    return RouteStation(station=station, mile_marker=mile, distance_to_route_miles=0.1)


class FuelOptimizeTests(SimpleTestCase):
    def test_short_trip_no_purchase(self):
        plan = plan_fuel_stops([], total_distance_miles=100, max_range_miles=500, mpg=10)
        self.assertTrue(plan.feasible)
        self.assertEqual(plan.stops, [])
        self.assertEqual(plan.total_cost_usd, 0.0)

    def test_prefers_cheaper_station(self):
        # 600 mi trip, stations at 200 (expensive) and 400 (cheap)
        stations = [_rs(200, 5.0, 1), _rs(400, 2.0, 2)]
        plan = plan_fuel_stops(stations, total_distance_miles=600, max_range_miles=500, mpg=10)
        self.assertTrue(plan.feasible)
        self.assertGreater(plan.total_gallons, 0)
        # Should buy primarily at the cheap station
        cheap = [s for s in plan.stops if s.station_id == 2]
        self.assertTrue(cheap)
        self.assertGreater(cheap[0].gallons, 0)

    def test_infeasible_gap(self):
        stations = [_rs(100, 3.0, 1)]
        with self.assertRaises(FuelPlanError):
            plan_fuel_stops(stations, total_distance_miles=800, max_range_miles=500, mpg=10)
