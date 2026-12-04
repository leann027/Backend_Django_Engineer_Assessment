import functools
import math
from collections import defaultdict
from pathlib import Path

import requests
from django.conf import settings
from django.core.cache import cache

from trips.geo import city_coordinates, city_key, miles_between
from trips.models import FuelStation
from trips.optimizer import MAX_RANGE_MILES, MILES_PER_GALLON, plan_fuel_stops

ORS_DIRECTIONS_URL = "https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson"
METERS_PER_MILE = 1609.344
ROUTE_CACHE_SECONDS = 24 * 60 * 60  # roads rarely change; a day keeps memory bounded
CORRIDOR_MILES = 15  # stations sit at their city's center point, not at their exit
GRID_DEGREES = 0.5


class InvalidLocation(ValueError):
    pass


@functools.cache  # the files never change while the server runs; parsing them takes a while
def known_cities():
    data = Path(settings.BASE_DIR) / "data"
    places, fallback = data / "2025_Gaz_place_national.txt", data / "city-coordinates-fallback.csv"
    return city_coordinates(places, fallback)[0]


def parse_location(text):
    """'lat,lon' or 'City, ST' in the 48 contiguous states -> (lat, lon)."""
    try:
        lat, lon = (float(part) for part in text.split(","))
        point = (lat, lon)
    except ValueError:
        city, _, state = text.rpartition(",")
        point = known_cities().get((city_key(city), state.strip()))
    # shortcut: a bounding box also lets in border strips of Canada and Mexico; use state shapes if that matters.
    if point is None or not (24.4 <= point[0] <= 49.4 and -124.8 <= point[1] <= -66.9):
        raise InvalidLocation(f'Not a known "City, ST" or "lat,lon" in the 48 contiguous states: {text}')
    return point


def fetch_route(start, finish):
    """(route GeoJSON feature, routing API calls made: 0 when cached)."""
    key = f"route:{start[0]},{start[1]}:{finish[0]},{finish[1]}"
    if (route := cache.get(key)) is not None:
        return route, 0
    response = requests.post(
        ORS_DIRECTIONS_URL,
        json={"coordinates": [[start[1], start[0]], [finish[1], finish[0]]]},
        headers={"Authorization": settings.ORS_API_KEY},
        timeout=30,
    )
    # ORS code 2010: no road near a point, a client problem. Any other 404 is the provider's (a non-JSON body raises here).
    if response.status_code == 404 and response.json().get("error", {}).get("code") == 2010:
        raise InvalidLocation("No road found near the start or finish location.")
    response.raise_for_status()
    route = response.json()["features"][0]
    cache.set(key, route, ROUTE_CACHE_SECONDS)
    return route, 1


def cell(degrees):
    return math.floor(degrees / GRID_DEGREES)


def miles_on_route(stations, line, route_miles):
    """{opis_id: mile along the route} for the stations within CORRIDOR_MILES of `line`, a list of (lat, lon).

    Miles are scaled so the whole `line` measures `route_miles`: our flat-earth miles drift on long routes.
    """
    grid = defaultdict(list)  # only the stations in the cells around each segment get measured: speed
    for s in stations:
        grid[cell(s.lat), cell(s.lon)].append(s)
    closest = {}  # opis_id -> (miles away, mile along the route)
    mile = 0.0
    for a, b in zip(line, line[1:]):
        lat_margin = CORRIDOR_MILES / 69
        lon_margin = CORRIDOR_MILES / (69 * math.cos(math.radians(max(abs(a[0]), abs(b[0])) + lat_margin)))
        scale = math.cos(math.radians((a[0] + b[0]) / 2))  # flat projection, fine for one segment
        dx, dy = (b[1] - a[1]) * scale, b[0] - a[0]
        length2 = dx * dx + dy * dy
        segment = miles_between(a, b)
        for i in range(cell(min(a[0], b[0]) - lat_margin), cell(max(a[0], b[0]) + lat_margin) + 1):
            for j in range(cell(min(a[1], b[1]) - lon_margin), cell(max(a[1], b[1]) + lon_margin) + 1):
                for s in grid.get((i, j), ()):
                    px, py = (s.lon - a[1]) * scale, s.lat - a[0]
                    t = max(0.0, min(1.0, (px * dx + py * dy) / length2)) if length2 else 0.0
                    distance = miles_between((s.lat, s.lon), (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
                    if distance <= CORRIDOR_MILES and distance < closest.get(s.opis_id, (math.inf,))[0]:
                        closest[s.opis_id] = (distance, mile + t * segment)
        mile += segment
    scale = route_miles / mile if mile else 0.0  # a zero-length line: start and finish snap to one point
    return {opis_id: at * scale for opis_id, (_, at) in closest.items()}


def plan_trip(start, finish):
    route, routing_api_calls = fetch_route(parse_location(start), parse_location(finish))
    line = [(lat, lon) for lon, lat in route["geometry"]["coordinates"]]
    route_miles = route["properties"]["summary"]["distance"] / METERS_PER_MILE
    stations = {s.opis_id: s for s in FuelStation.objects.all()}
    on_route = miles_on_route(stations.values(), line, route_miles)
    plan = plan_fuel_stops(route_miles, [(mile, stations[opis_id].price, opis_id) for opis_id, mile in on_route.items()])
    stops = []
    for stop in plan["stops"]:
        s = stations[stop["station_id"]]
        stops.append({
            "name": s.name, "address": s.address, "city": s.city, "state": s.state,
            "lat": s.lat, "lon": s.lon, "price": s.price, **stop,
        })
    return {
        "route": {"miles": route_miles, "geometry": route["geometry"]},
        "stops": stops,
        "total_gallons": plan["total_gallons"],
        "total_cost": plan["total_cost"],
        "routing_api_calls": routing_api_calls,
        "assumptions": {"start_tank": "full", "max_range_miles": MAX_RANGE_MILES, "miles_per_gallon": MILES_PER_GALLON},
    }
