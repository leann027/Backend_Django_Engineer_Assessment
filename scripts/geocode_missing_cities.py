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

from trips.management.commands.load_stations import CANADIAN_PROVINCES, DATA, place_name  # noqa: E402

GEOCODE_URL = "https://api.heigit.org/pelias/v1/search"


def main():
    load_dotenv(ROOT / ".env")
    with open(DATA / "2025_Gaz_place_national.txt", encoding="utf-8") as f:
        known = {(place_name(row["NAME"]).upper(), row["USPS"]) for row in csv.DictReader(f, delimiter="|")}
    with open(DATA / "fuel-prices.csv", encoding="utf-8") as f:
        missing = {
            (row["City"].strip().upper(), row["State"]): row["City"].strip()
            for row in csv.DictReader(f)
            if row["State"] not in CANADIAN_PROVINCES and (row["City"].strip().upper(), row["State"]) not in known
        }

    found, not_found = [], []
    for (_, state), city in sorted(missing.items()):
        response = requests.get(
            GEOCODE_URL,
            headers={"Authorization": os.environ["ORS_API_KEY"]},
            params={"text": f"{city}, {state}", "boundary.country": "US", "layers": "locality,localadmin,neighbourhood", "size": 1},
            timeout=10,
        )
        response.raise_for_status()
        features = response.json()["features"]
        # Pelias returns its best guess even for a wrong state: only accept a result in the right one.
        if features and features[0]["properties"].get("region_a") == state:
            lon, lat = features[0]["geometry"]["coordinates"]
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
