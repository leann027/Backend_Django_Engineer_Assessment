# Backend Django Engineer Assessment

A Django API that takes a start and a finish location in the contiguous US and returns the driving route, the cheapest
fuel stops along it (500-mile range, 10 mpg) and the total fuel cost, with one routing API call per trip.

Task, findings and design decisions: [docs/assessment.md](docs/assessment.md).
Postman collection: [docs/trip-api.postman_collection.json](docs/trip-api.postman_collection.json).

## Run it

```bash
uv sync
cp .env.example .env   # add your OpenRouteService API key
uv run python manage.py migrate
uv run python manage.py load_stations   # fuel stations with coordinates, no API calls
uv run python manage.py runserver
uv run python manage.py test trips      # 45 tests, routing mocked
```

## Use it

`GET /api/trip?start=...&finish=...`. Each end is `"City, ST"` or `"lat,lon"`.

```bash
curl -G localhost:8000/api/trip --data-urlencode "start=Dallas, TX" --data-urlencode "finish=Chicago, IL"
```

```jsonc
{
  "route": {"miles": 965.89, "geometry": {"type": "LineString", "coordinates": [/* 5,299 [lon, lat] points */]}},
  "stops": [
    {"name": "One9 #1248", "address": "I-45, EXIT 271", "city": "Wilmer", "state": "TX",
     "lat": 32.597428, "lon": -96.680905, "price": 2.75566666,
     "station_id": 63669, "mile": 4.35, "gallons": 0.43, "cost": 1.20},
    /* ... 3 more ... */
    {"name": "HUCKS FOOD & FUEL #379", "address": "I-57, EXIT 53", "city": "Marion", "state": "IL",
     "lat": 37.734445, "lon": -88.941164, "price": 2.929,
     "station_id": 69861, "mile": 647.57, "gallons": 29.32, "cost": 85.87}
  ],
  "total_gallons": 46.59,
  "total_cost": 134.49,
  "routing_api_calls": 1,   // 0 when the route is cached (24 h)
  "assumptions": {"start_tank": "full", "max_range_miles": 500, "miles_per_gallon": 10},
  "map_url": "http://localhost:8000/map?start=Dallas%2C+TX&finish=Chicago%2C+IL"
}
```

Numbers are shortened here; the API returns them unrounded. `map_url` opens a Leaflet page that draws the route and
the stops.

| Status | When |
|---|---|
| 200 | A plan was found. |
| 400 | `start` or `finish` is missing, unknown, ambiguous or outside the 48 contiguous states, or has no road nearby. |
| 405 | Any method other than GET. |
| 422 | Some stretch of the route has no fuel station within 500 miles. |
| 502 | The routing provider failed or timed out. |

Errors are JSON: `{"error": "..."}`.

## How it works

1. **Stations, offline.** The prices CSV has no coordinates, and its addresses are highway exits. `load_stations`
   matches each station's city and state against the US Census Gazetteer, plus a one-time geocoded fallback file, and
   stores 6,551 stations in SQLite. Locating stations never calls an API at request time.
2. **Route, one call.** `"City, ST"` resolves locally against the same Gazetteer. The route comes from OpenRouteService
   in a single directions call and is cached for 24 hours.
3. **Stations on the route.** Stations within 15 miles of the route are kept, and each is projected onto it to get its
   mile marker. A coarse grid keeps this fast.
4. **Cheapest stops.** It's a greedy algorithm for a fixed tank. If a cheaper station is within range, buy just enough
   fuel to reach the nearest one. If not, fill up and go to the cheapest station in range. The vehicle starts with a
   full tank.

Known limits: stations sit at their city's center, not at their exit, which is why the corridor is 15 miles wide, and
the detour to a station is not priced. Because the plan is cost-optimal only, a stop can be tiny (0.43 gal above).
More in [docs/assessment.md](docs/assessment.md).
