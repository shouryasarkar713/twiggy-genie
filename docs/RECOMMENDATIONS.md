# Suggestions by time of day and weather

`app/services/suggestions.py`, `app/services/weather.py`, `app/dish_tags.json`. Exposed as `GET /api/suggestions`, the MCP tool `get_suggestions`, a panel on the chat page, and Genie.

## Candidates

The same search as everywhere else: restaurants open now in the user's city, dishes safe for their diet and allergies, within their budget. A dish is then kept only if its tags include the current meal period. Nothing is ever added to a cart.

| Period | Local time |
|---|---|
| breakfast | 06:00–11:00 |
| lunch | 11:00–15:00 |
| afternoon snack | 15:00–17:00 |
| evening snack | 17:00–19:00 |
| dinner | 19:00–23:00 |
| late night | 23:00–06:00 |

The city is the one on the signed-in user's profile; changing it in Account changes the suggestions and the weather reading (cached per location), and the panel names it. The server's or developer's location is never used.

All dataset cities are in `Asia/Kolkata`; an unknown city falls back to it. The server's own timezone is not used.

## Weather

[Open-Meteo](https://open-meteo.com/en/docs) `current=temperature_2m,precipitation,weather_code`, no key, free for non-commercial use. Only the city's centre coordinates are sent. 3 s timeout, cached 10 minutes (failures 1 minute). `WEATHER_ENABLED=0` turns it off.

`rainy` (precipitation or a wet weather code), else `hot` (≥30 °C), `cool` (≤20 °C), `pleasant`. With no reading, the page says so and ranks by time only.

## Ranking

`3 + dish rating/5 + restaurant rating/5 − ETA/200`, `+2` if tagged for the weather, `+1.5` if ordered before; one per dish name, at most two per restaurant. Ties by price then id. Each result carries its reasons.

The tags are a hand-written judgement, one line per dish, meant to be edited. This menu has no soups or drinks, so weather only nudges between warm and lighter food. None of it is health advice.

`TWIGGY_NOW` freezes the clock for demos but not the weather, which is always current.
