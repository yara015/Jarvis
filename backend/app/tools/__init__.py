"""Tool registry for Jarvis."""

from app.tools.geopolitics import geopolitics_insights
from app.tools.weather import weather_recommendation

__all__ = ["geopolitics_insights", "weather_recommendation"]
