"""
Cost-optimal fuel planning along a fixed route.

Assumptions:
- Leave origin with a full tank (MAX_RANGE_MILES of range).
- Gallons burned ≈ distance / MPG (fixed by route length).
- Optimization chooses *where* to buy to minimize spend.
- Station detours ignored; corridor stations treated as on-route.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings

from routing.services.stations import RouteStation


@dataclass(frozen=True)
class FuelStopPlan:
    order: int
    station_id: int
    name: str
    address: str
    city: str
    state: str
    lat: float
    lng: float
    price_per_gallon: float
    mile_marker: float
    gallons: float
    cost_usd: float


@dataclass(frozen=True)
class FuelPlan:
    stops: list[FuelStopPlan]
    total_cost_usd: float
    total_gallons: float
    feasible: bool
    message: str = ""


class FuelPlanError(ValueError):
    pass


def plan_fuel_stops(
    route_stations: list[RouteStation],
    total_distance_miles: float,
    max_range_miles: float | None = None,
    mpg: float | None = None,
) -> FuelPlan:
    max_range = max_range_miles if max_range_miles is not None else settings.MAX_RANGE_MILES
    mpg_val = mpg if mpg is not None else settings.MPG
    if mpg_val <= 0 or max_range <= 0:
        raise FuelPlanError("Invalid vehicle parameters")

    if total_distance_miles <= 0:
        return FuelPlan(stops=[], total_cost_usd=0.0, total_gallons=0.0, feasible=True)

    # Short trip: start with full tank, no purchase needed
    if total_distance_miles <= max_range:
        gallons_used = total_distance_miles / mpg_val
        return FuelPlan(
            stops=[],
            total_cost_usd=0.0,
            total_gallons=0.0,
            feasible=True,
            message=(
                f"Trip fits in one tank ({total_distance_miles:.1f} mi ≤ {max_range:.0f} mi). "
                f"~{gallons_used:.1f} gal used from the starting full tank; no purchase required."
            ),
        )

    if not route_stations:
        raise FuelPlanError(
            "No fuel stations found along the route corridor; cannot plan refuels."
        )

    # Positions: 0 = start, then stations, then finish
    positions = [0.0] + [rs.mile_marker for rs in route_stations] + [total_distance_miles]
    prices = [None] + [rs.station.retail_price for rs in route_stations] + [None]
    n_stops = len(route_stations)

    # Verify consecutive gaps are reachable with a full tank
    for i in range(len(positions) - 1):
        gap = positions[i + 1] - positions[i]
        if gap > max_range + 1e-6:
            raise FuelPlanError(
                f"Infeasible: {gap:.1f} mi gap between mile {positions[i]:.1f} "
                f"and {positions[i + 1]:.1f} exceeds max range {max_range:.0f} mi."
            )

    # Greedy / next-cheaper algorithm (classic continuous-fuel gas-station problem)
    # current_fuel in miles of range remaining
    current_range = max_range  # full tank at start
    current_pos_idx = 0
    purchases: dict[int, float] = {}  # station list index → gallons

    while positions[current_pos_idx] < total_distance_miles - 1e-9:
        cur_mile = positions[current_pos_idx]
        remaining_to_finish = total_distance_miles - cur_mile

        # Reachable station indices (1..n_stops) and finish (n_stops+1)
        reachable = []
        for j in range(current_pos_idx + 1, len(positions)):
            if positions[j] - cur_mile > max_range + 1e-9:
                break
            reachable.append(j)
        if not reachable:
            raise FuelPlanError("Infeasible: stranded with no reachable stop/finish.")

        # If finish is reachable with current fuel, done (no more purchases)
        if current_range + 1e-9 >= remaining_to_finish:
            break

        # Among reachable stations (not finish)
        reachable_stations = [j for j in reachable if j <= n_stops]

        tank_capacity = max_range
        finish_idx = n_stops + 1

        # At origin: do not buy; drive to the nearest reachable station.
        if current_pos_idx == 0:
            if not reachable_stations:
                raise FuelPlanError(
                    "Infeasible: finish not reachable and no fuel stations within range."
                )
            next_idx = reachable_stations[0]
            drive = positions[next_idx] - cur_mile
            current_range -= drive
            current_pos_idx = next_idx
            continue

        # At a station (index 1..n_stops)
        here = current_pos_idx
        price_here = prices[here]
        assert price_here is not None

        cheaper = [
            j
            for j in reachable_stations
            if j > here and prices[j] is not None and prices[j] < price_here
        ]

        if cheaper:
            target = cheaper[0]  # nearest cheaper station ahead
            need = positions[target] - cur_mile
            buy_miles = min(max(0.0, need - current_range), tank_capacity - current_range)
            if buy_miles > 1e-9:
                gallons = buy_miles / mpg_val
                purchases[here - 1] = purchases.get(here - 1, 0.0) + gallons
                current_range += buy_miles
            drive = positions[target] - cur_mile
            current_range -= drive
            current_pos_idx = target
            continue

        # No cheaper station ahead within range.
        # If the finish is within a full tank, buy only enough to get there.
        if remaining_to_finish <= max_range + 1e-9:
            buy_miles = min(
                max(0.0, remaining_to_finish - current_range),
                tank_capacity - current_range,
            )
            if buy_miles > 1e-9:
                gallons = buy_miles / mpg_val
                purchases[here - 1] = purchases.get(here - 1, 0.0) + gallons
                current_range += buy_miles
            current_range -= remaining_to_finish
            current_pos_idx = finish_idx
            continue

        if not reachable_stations:
            raise FuelPlanError(
                "Infeasible: finish not reachable and no fuel stations within range."
            )

        # Fill up and move to the cheapest reachable station (furthest on ties).
        buy_miles = tank_capacity - current_range
        if buy_miles > 1e-9:
            gallons = buy_miles / mpg_val
            purchases[here - 1] = purchases.get(here - 1, 0.0) + gallons
            current_range = tank_capacity
        best = min(reachable_stations, key=lambda j: (prices[j], -positions[j]))
        drive = positions[best] - cur_mile
        current_range -= drive
        current_pos_idx = best

    stops: list[FuelStopPlan] = []
    total_cost = 0.0
    total_gallons = 0.0
    order = 1
    for idx in sorted(purchases):
        gallons = purchases[idx]
        if gallons <= 1e-9:
            continue
        rs = route_stations[idx]
        cost = gallons * rs.station.retail_price
        total_cost += cost
        total_gallons += gallons
        stops.append(
            FuelStopPlan(
                order=order,
                station_id=rs.station.opis_id,
                name=rs.station.name,
                address=rs.station.address,
                city=rs.station.city,
                state=rs.station.state,
                lat=rs.station.lat,
                lng=rs.station.lng,
                price_per_gallon=rs.station.retail_price,
                mile_marker=rs.mile_marker,
                gallons=round(gallons, 3),
                cost_usd=round(cost, 2),
            )
        )
        order += 1

    return FuelPlan(
        stops=stops,
        total_cost_usd=round(total_cost, 2),
        total_gallons=round(total_gallons, 3),
        feasible=True,
    )
