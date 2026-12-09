# Fuel Route API

Django API that plans a USA driving route, picks **cost-effective fuel stops** from the provided truck-stop price list, and returns the route geometry plus **total fuel spend**.

## What it does

`GET /api/route/?start=Chicago,%20IL&finish=Los%20Angeles,%20CA`

Returns:

- Route GeoJSON (`LineString`)
- Ordered fuel stops (price, gallons, cost, mile marker)
- Total gallons purchased and total USD cost

Vehicle assumptions (from the brief):

- Max range: **500 miles**
- Efficiency: **10 MPG** (50-gallon tank)
- Start with a **full tank** (documented in the response)

## Design (external calls)

1. Resolve start/finish via offline US city table when possible; Nominatim only on miss
2. **One** OSRM driving-route call for geometry + distance
3. Match CSV stations within a **5-mile** corridor (in-memory KD-tree)
4. Greedy cost optimizer over stations ordered along the route

Fuel prices come only from `data/fuel-prices-for-be-assessment.csv` (no live gas API).

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```bash
uv venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
uv sync

python manage.py migrate
python manage.py import_fuel_prices --replace
python manage.py runserver 127.0.0.1:8765
```

Open:

- Demo UI: http://127.0.0.1:8765/
- Health: http://127.0.0.1:8765/api/health/
- Route API: http://127.0.0.1:8765/api/route/?start=Chicago,%20IL&finish=Dallas,%20TX

### Postman

| Method | URL |
|--------|-----|
| GET | `http://127.0.0.1:8765/api/route/?start=Chicago, IL&finish=Los Angeles, CA` |

`start` / `finish` accept `City, ST` or `lat,lng`.

## Project layout

```text
config/           Django project settings
routing/          App: models, API, services, import command
  services/       geocode, OSRM, corridor match, optimizer
data/             fuel CSV + offline uscities.csv
templates/        small demo page for the API
```

## Tests

```bash
python manage.py test routing
```
