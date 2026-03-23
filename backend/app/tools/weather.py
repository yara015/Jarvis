"""Weather recommendation tool."""

from __future__ import annotations

import logging

import requests

from app.core.config import settings

logger = logging.getLogger(__name__)


def _normalize_location(user_input: str) -> str:
    text = user_input.strip()
    lowered = text.lower()
    markers = ["in ", "at ", "for ", "weather in ", "weather at ", "weather for "]
    for marker in markers:
        idx = lowered.find(marker)
        if idx != -1:
            candidate = text[idx + len(marker) :].strip(" ?.,!")
            if candidate:
                return candidate
    return text


def weather_recommendation(location: str) -> dict[str, str]:
    """Fetch current weather for a location using OpenWeatherMap API."""
    api_key = (settings.weather_api_key or "").strip()
    if not api_key:
        raise RuntimeError("WEATHER_API_KEY is not configured.")

    normalized = _normalize_location(location)
    if not normalized:
        raise ValueError("Location is required.")

    url = f"{settings.weather_api_base_url.rstrip('/')}/weather"
    logger.info("weather_request | location=%s", normalized)
    try:
        response = requests.get(
            url,
            params={
                "q": normalized,
                "appid": api_key,
                "units": "metric",
            },
            timeout=20,
        )
        response.raise_for_status()
    except requests.RequestException as e:
        logger.exception("weather_request_failed | location=%s error=%s", normalized, e)
        raise

    payload = response.json()
    main = payload.get("main", {})
    weather_list = payload.get("weather") or []
    condition = weather_list[0] if weather_list else {}
    wind = payload.get("wind", {})
    sys_data = payload.get("sys", {})

    # wind.speed from OpenWeatherMap is m/s when units=metric; convert to kph
    wind_speed_ms = wind.get("speed") or 0
    wind_kph = round(float(wind_speed_ms) * 3.6, 1)

    return {
        "location": payload.get("name") or normalized,
        "region": "",
        "country": sys_data.get("country", ""),
        "temperature_c": str(main.get("temp", "")),
        "feelslike_c": str(main.get("feels_like", "")),
        "condition": condition.get("description", ""),
        "humidity": str(main.get("humidity", "")),
        "wind_kph": str(wind_kph),
    }


def format_weather_summary(data: dict[str, str]) -> str:
    place = ", ".join(filter(None, [data.get("location"), data.get("region"), data.get("country")]))
    return (
        f"The current weather in {place} is {data.get('condition')}, "
        f"with {data.get('temperature_c')}°C. It feels like {data.get('feelslike_c')}°C, "
        f"humidity is {data.get('humidity')} percent, and wind speed is {data.get('wind_kph')} kph."
    )
