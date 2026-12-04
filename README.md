# Backend Django Engineer Assessment

Task, findings and design decisions: [docs/assessment.md](docs/assessment.md).
Postman collection: [docs/trip-api.postman_collection.json](docs/trip-api.postman_collection.json).

```bash
uv sync
cp .env.example .env   # add your OpenRouteService API key
uv run python manage.py migrate
uv run python manage.py load_stations   # fuel stations with coordinates, no API calls
uv run python manage.py runserver
```
