import csv
import math
import re
from collections import defaultdict
from itertools import combinations

SAME_PLACE_MILES = 15  # the route corridor's width: closer same-name places are interchangeable


def miles_between(a, b):
    """Equirectangular approximation, accurate enough at these distances."""
    (lat1, lon1), (lat2, lon2) = a, b
    return 69.0 * math.hypot(lat1 - lat2, (lon1 - lon2) * math.cos(math.radians((lat1 + lat2) / 2)))


def place_name(gazetteer_name):
    """'Abbeville city' -> 'Abbeville', 'Ash Fork CDP' -> 'Ash Fork': drop the trailing type words."""
    return re.sub(r"(\s+[a-z(][^A-Z]*)+$", "", gazetteer_name.strip().removesuffix(" CDP"))


def city_key(name):
    """'Saint Louis' and 'St. Louis' -> 'STLOUIS', 'Mc Calla' and 'McCalla' -> 'MCCALLA'."""
    name = re.sub(r"\bSAINTE\b", "STE", name.upper())
    name = re.sub(r"\bSAINT\b", "ST", name)
    return re.sub(r"[^A-Z0-9]", "", name)


def read_gazetteer(path):
    """Return ({(city_key, state): (lat, lon)}, ambiguous keys) from the Census places file."""
    candidates = defaultdict(list)
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="|"):
            key = (city_key(place_name(row["NAME"])), row["USPS"])
            candidates[key].append((float(row["INTPTLAT"]), float(row["INTPTLONG"])))
    # Same name twice in a state, often 100+ miles apart: a wrong location is worse than no location.
    ambiguous = {
        key for key, points in candidates.items()
        if any(miles_between(a, b) > SAME_PLACE_MILES for a, b in combinations(points, 2))
    }
    coordinates = {key: points[0] for key, points in candidates.items() if key not in ambiguous}
    return coordinates, ambiguous


def city_coordinates(places, fallback):
    """Like read_gazetteer, plus the fallback CSV for the cities the Gazetteer names differently."""
    coordinates, ambiguous = read_gazetteer(places)
    with open(fallback, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            coordinates.setdefault((city_key(row["city"]), row["state"]), (float(row["lat"]), float(row["lon"])))
    return coordinates, ambiguous
