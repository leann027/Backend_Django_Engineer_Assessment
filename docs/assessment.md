# Assessment: Backend Django Engineer

## Task
Build an API that takes a start and a finish location, both within the USA, and returns:
- A map of the route.
- The optimal (cheapest) places to fuel up along the route, based on the provided fuel prices.
- Vehicle max range: 500 miles, so several fuel stops may be needed.
- Total money spent on fuel, assuming 10 miles per gallon.
- Fuel prices: `data/fuel-prices.csv`.
- A free map/routing API of our choice.

## Requirements
- Latest stable Django (6.1.4).
- Fast responses.
- Few calls to the routing API: one is ideal, two or three are acceptable.
- Loom video (5 min max): Postman demo plus a quick code overview.
- Share the code on GitHub, plus the Loom link.
- Deadline: 3 days after receipt (received 2026-12-03, due 2026-12-06).

## Out of scope
- Authentication.
- Routes outside the 48 contiguous states (no Alaska, Hawaii or Canada).
- Intermediate waypoints.
- Live fuel prices: the CSV is the only source.
- A frontend beyond the demo map page.

## It fails even if it works when
- A request makes more than 3 routing API calls.
- Repeating a request is still slow (no caching).
- The chosen stops are not the cheapest ones.
- The Loom runs over 5 minutes.

## Data findings (`data/fuel-prices.csv`)
- 8,151 rows; columns: `OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price`.
- No coordinates. Addresses are mostly highway descriptions (`I-44, EXIT 283 & US-69`), not street addresses.
- 620 rows are in Canadian provinces (AB, BC, MB, NB, NS, ON, QC, SK, YT): dropped.
- 7,531 US rows, 6,626 unique stations. Duplicated IDs share the address but differ in name and price (median spread $0.07, max $0.90): keep the lowest price.
- Many `City` values have trailing whitespace.
- Sparse coverage: California has 8 stations, all in the southeast (El Centro, Coachella). Some routes have no station within 500 miles.
- Matching `(City, State)` against the 2025 US Census Gazetteer places file locates 6,254 of the 6,626 US stations (94.4%). Names are compared normalized: type words dropped ("city", "CDP"), case, spaces and punctuation ignored, "Saint" read as "St" ("Saint Louis" = "St. Louis city", "Mc Calla" = "McCalla CDP").
- Some names repeat within a state, often 100+ miles apart (Wilmington IL, Mesquite TX). Repeats more than 15 miles apart are treated as ambiguous and not used (29 stations); closer ones are interchangeable.

## Design decisions
- **Routing:** OpenRouteService (free API key, 2,000 directions/day). Base URL `https://api.heigit.org/openrouteservice/v2` (the old `api.openrouteservice.org` host was shut down in Nov 2026). One directions call per request.
- **Station coordinates:** geocoded offline once (Census Gazetteer, plus a one-time fallback), stored in SQLite, loaded into memory at startup. Zero API calls at request time. The fallback is `scripts/geocode_missing_cities.py`: ORS geocoding (`https://api.heigit.org/pelias/v1/search`, 3,000 calls/day), accepting a result only when exactly one locality in that state has the same normalized name, committed as `data/city-coordinates-fallback.csv`. It resolves 203 of the 238 remaining cities. Gazetteer coordinates win over the fallback. `load_stations` loads 6,551 stations and skips (and counts) 75 without coordinates.
- **Known limit:** each station sits at its city's Census interior point, not at its exit. In large cities a station on an outer interstate can be more than 15 miles from that point; story 3 should size the corridor with this in mind.
- **Start/finish input:** `"City, ST"` resolved locally against the Gazetteer (no API call), or raw coordinates. Free-form addresses fall back to ORS geocoding (max 3 calls in total).
- **Stations on the route:** stations within a 10–15 mile corridor, projected onto the route to get their mile marker.
- **Stop selection:** greedy "next cheaper reachable station" with partial fills (optimal for a fixed tank).
- **Start assumption:** the vehicle starts with a full tank (500 miles). The total is the money spent at fuel stops along the route, so a trip under 500 miles costs $0. An empty start was dropped: it needs a station at the origin, and cities like Los Angeles have none in the dataset. Stated in the response's `assumptions`.
- **Errors:** 400 for invalid or non-US input, 422 when a leg has no reachable station, 502/503 when the routing provider fails.
- **Response:** JSON with route summary, GeoJSON (route and stops), fuel stops, total gallons, total cost, `routing_api_calls`, and a `map_url` to a Leaflet view.
- **Language:** everything in the repo (code, docs, commits) is in English.

## To do
- [x] Fuel prices CSV in `data/`.
- [x] ORS API key in `.env` (verified).
- [ ] Build: `load_stations` command, services (routing, stations, optimizer), view, map page, tests.
- [ ] Postman collection.
- [ ] GitHub repo and Loom.
