"""One-time: geocode the station cities the Census Gazetteer misses, with ORS (Pelias).

Writes data/city-coordinates-fallback.csv, which `load_stations` reads, so loading
stations never calls an API. Run once: uv run python scripts/geocode_missing_cities.py
"""
import csv
import os
import sys
import time
from pathlib import Path

import django
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from trips.geo import city_key, place_name  # noqa: E402
from trips.management.commands.load_stations import CANADIAN_PROVINCES, DATA  # noqa: E402

GEOCODE_URL = "https://api.heigit.org/pelias/v1/search"


def main():
    load_dotenv(ROOT / ".env")
    with open(DATA / "2025_Gaz_place_national.txt", encoding="utf-8") as f:
        known = {(city_key(place_name(row["NAME"])), row["USPS"]) for row in csv.DictReader(f, delimiter="|")}
    with open(DATA / "fuel-prices.csv", encoding="utf-8") as f:
        missing = {
            (city_key(row["City"]), row["State"]): row["City"].strip()
            for row in csv.DictReader(f)
            if row["State"] not in CANADIAN_PROVINCES and (city_key(row["City"]), row["State"]) not in known
        }

    found, not_found = [], []
    for (_, state), city in sorted(missing.items()):
        response = requests.get(
            GEOCODE_URL,
            headers={"Authorization": os.environ["ORS_API_KEY"]},
            params={"text": f"{city}, {state}", "boundary.country": "US", "layers": "locality,localadmin", "size": 5},
            timeout=10,
        )
        response.raise_for_status()
        # Pelias returns a best guess even for another town or state: accept only one exact match.
        matches = [
            feature
            for feature in response.json()["features"]
            if feature["properties"].get("region_a") == state and city_key(feature["properties"]["name"]) == city_key(city)
        ]
        if len(matches) == 1:
            lon, lat = matches[0]["geometry"]["coordinates"]
            found.append((city, state, lat, lon))
        else:
            not_found.append(f"{city}, {state}")
        time.sleep(0.7)  # stay well under the free plan's per-minute limit

    with open(DATA / "city-coordinates-fallback.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["city", "state", "lat", "lon"])
        writer.writerows(found)
    print(f"Geocoded {len(found)} of {len(missing)} cities. Not found: {', '.join(not_found) or 'none'}")


if __name__ == "__main__":
    main()
