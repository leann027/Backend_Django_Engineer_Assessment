import functools
import math
from pathlib import Path

import requests
from django.conf import settings
from django.core.cache import cache

from trips.geo import city_key, miles_between, read_gazetteer
from trips.models import FuelStation
from trips.optimizer import plan_fuel_stops

ORS_DIRECTIONS_URL = "https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson"
METERS_PER_MILE = 1609.344
ROUTE_CACHE_SECONDS = 24 * 60 * 60  # roads rarely change; a day keeps memory bounded
CORRIDOR_MILES = 15  # stations sit at their city's center point, not at their exit


class InvalidLocation(ValueError):
    pass


@functools.cache  # the file never changes while the server runs; parsing it takes a while
def gazetteer():
    coordinates, _ambiguous = read_gazetteer(Path(settings.BASE_DIR) / "data" / "2025_Gaz_place_national.txt")
    return coordinates


def parse_location(text):
    """'lat,lon' or 'City, ST' in the 48 contiguous states -> (lat, lon)."""
    try:
        lat, lon = (float(part) for part in text.split(","))
        point = (lat, lon)
    except ValueError:
        city, _, state = text.rpartition(",")
        point = gazetteer().get((city_key(city), state.strip()))
    # shortcut: a bounding box also lets in border strips of Canada and Mexico; use state shapes if that matters.
    if point is None or not (24.4 <= point[0] <= 49.4 and -124.8 <= point[1] <= -66.9):
        raise InvalidLocation(f'Not a known "City, ST" or "lat,lon" in the 48 contiguous states: {text}')
    return point


def fetch_route(start, finish):
    key = f"route:{start[0]},{start[1]}:{finish[0]},{finish[1]}"
    if (route := cache.get(key)) is None:
        response = requests.post(
            ORS_DIRECTIONS_URL,
            json={"coordinates": [[start[1], start[0]], [finish[1], finish[0]]]},
            headers={"Authorization": settings.ORS_API_KEY},
            timeout=30,
        )
        response.raise_for_status()
        route = response.json()["features"][0]
        cache.set(key, route, ROUTE_CACHE_SECONDS)
    return route


def place_on_route(point, line):
    """(mile along `line`, miles away from it) of the closest point of `line`, a list of (lat, lon)."""
    closest_distance, closest_mile, mile = math.inf, 0.0, 0.0
    for a, b in zip(line, line[1:]):
        scale = math.cos(math.radians((a[0] + b[0]) / 2))  # flat projection, fine for one segment
        dx, dy = (b[1] - a[1]) * scale, b[0] - a[0]
        px, py = (point[1] - a[1]) * scale, point[0] - a[0]
        length2 = dx * dx + dy * dy
        t = max(0.0, min(1.0, (px * dx + py * dy) / length2)) if length2 else 0.0
        distance = miles_between(point, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        segment = miles_between(a, b)
        if distance < closest_distance:
            closest_distance, closest_mile = distance, mile + t * segment
        mile += segment
    return closest_mile, closest_distance


def plan_trip(start, finish):
    route = fetch_route(parse_location(start), parse_location(finish))
    line = [(lat, lon) for lon, lat in route["geometry"]["coordinates"]]
    route_miles = route["properties"]["summary"]["distance"] / METERS_PER_MILE
    stations = {s.opis_id: s for s in FuelStation.objects.all()}
    on_route = []
    for s in stations.values():
        mile, distance = place_on_route((s.lat, s.lon), line)
        if distance <= CORRIDOR_MILES:
            on_route.append((mile, s.price, s.opis_id))
    plan = plan_fuel_stops(route_miles, on_route)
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
    }
