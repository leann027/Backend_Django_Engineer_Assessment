MAX_RANGE_MILES = 500
MILES_PER_GALLON = 10
TANK_GALLONS = MAX_RANGE_MILES / MILES_PER_GALLON


class NoReachableStation(Exception):
    pass


def plan_fuel_stops(route_miles, stations):
    """Pick the cheapest fuel stops for a route, starting with a full tank.

    `stations` is a list of (mile_on_route, price_per_gallon, station_id).
    """
    stations = sorted(stations)
    stops = []
    fuel = TANK_GALLONS
    position = 0
    current = None  # the start: no station, tank already full

    def buy(station, gallons):
        nonlocal fuel
        if gallons > 0:
            mile, price, station_id = station
            stops.append({"station_id": station_id, "mile": mile, "gallons": gallons, "cost": gallons * price})
            fuel += gallons

    while True:
        reachable = [s for s in stations if position < s[0] <= position + MAX_RANGE_MILES and s[0] < route_miles]
        cheaper = [s for s in reachable if current and s[1] < current[1]]
        if route_miles - position <= MAX_RANGE_MILES and not cheaper:
            break
        if not reachable:
            raise NoReachableStation(f"No fuel station within {MAX_RANGE_MILES} miles after mile {position:.0f}")
        target = cheaper[0] if cheaper else min(reachable, key=lambda s: s[1])
        leg_gallons = (target[0] - position) / MILES_PER_GALLON
        if current and target[1] > current[1]:
            buy(current, TANK_GALLONS - fuel)  # cheaper here than anything ahead in range
        else:
            buy(current, leg_gallons - fuel)
        fuel -= leg_gallons
        position, current = target[0], target

    buy(current, (route_miles - position) / MILES_PER_GALLON - fuel)
    return {
        "stops": stops,
        "total_gallons": sum(s["gallons"] for s in stops),
        "total_cost": sum(s["cost"] for s in stops),
    }
