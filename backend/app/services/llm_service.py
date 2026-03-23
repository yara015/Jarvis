"""Free local LLM orchestration for Jarvis."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import requests

from app.core.config import settings
from app.tools.geopolitics import geopolitics_insights
from app.tools.weather import format_weather_summary, weather_recommendation

logger = logging.getLogger(__name__)


class LLMService:
    """Route user intent to tools and return polished Jarvis responses."""

    WEATHER_KEYWORDS = (
        "weather",
        "temperature",
        "rain",
        "forecast",
        "humidity",
        "wind",
        "climate",
    )

    GEOPOLITICS_KEYWORDS = (
        "geopolitics",
        "geopolitical",
        "world news",
        "international news",
        "foreign policy",
        "diplomacy",
        "sanctions",
        "nato",
        "united nations",
        "global affairs",
        "international relations",
        "conflict",
        "middle east",
        "ukraine",
        "china",
        "russia",
        "indo-pacific",
        "security council",
        "summit",
        "treaty",
        "war",
        "at war",
        "invasion",
        "invade",
        "military",
        "ceasefire",
        "troops",
    )

    # Region slot must stay a place; models often wrongly put the country in topic + a continent in region.
    _GEO_CONTINENT_LIKE = frozenset(
        {
            "asia",
            "africa",
            "europe",
            "middle east",
            "the middle east",
            "north america",
            "south america",
            "latin america",
            "americas",
            "oceania",
            "global",
            "worldwide",
            "world",
            "indo-pacific",
            "indopacific",
            "eurasia",
        }
    )
    _GEO_WAR_TOPIC_WORDS = frozenset(
        {"war", "wars", "conflict", "conflicts", "invasion", "invasions", "military"}
    )
    _MAX_HISTORY_MESSAGES = 4
    _MAX_HISTORY_CHARS = 2200

    @classmethod
    def _heuristic_war_country_query(cls, text: str) -> tuple[str | None, str | None]:
        """
        Detect questions like 'Did India enter war?' → topic=war, region=country.
        Avoids LLM putting the country in topic and a continent in region.
        """
        t = text.strip()
        if not t:
            return None, None
        junk_places = frozenset(
            "the a an there it this that we they he she someone anybody nobody something".split()
        )

        def _title_place(s: str) -> str:
            return " ".join(w.capitalize() for w in s.split())

        patterns = [
            # Did India enter war / Has India entered into a war
            re.compile(
                r"\b(?:did|does|do|has|have|had|is|are|was|were)\s+"
                r"([A-Za-z][A-Za-z\s]{0,40}?)\s+"
                r"(?:enter(?:ed|ing|s)?|go(?:ne|ing|es)?|get(?:s|ting)?)\s+"
                r"(?:into\s+)?(?:a\s+)?(?:the\s+)?wars?\b",
                re.IGNORECASE,
            ),
            # Is India at war
            re.compile(
                r"\b(?:is|are|was|were)\s+([A-Za-z][A-Za-z\s]{0,40}?)\s+at\s+wars?\b",
                re.IGNORECASE,
            ),
            # War in India / conflict in Ukraine
            re.compile(
                r"\b(?:war|wars|conflict|conflicts|invasion)\s+(?:in|with)\s+"
                r"([A-Za-z][A-Za-z\s]{0,40}?)(?:\s*$|[\s?.,!])",
                re.IGNORECASE,
            ),
        ]
        for pat in patterns:
            m = pat.search(t)
            if not m:
                continue
            place = m.group(1).strip()
            low = place.lower()
            if not place or low in junk_places:
                continue
            return "war", _title_place(place)
        return None, None

    @classmethod
    def _user_text_implies_war_or_conflict(cls, user_text: str) -> bool:
        u = user_text.lower()
        return any(
            needle in u
            for needle in (
                " war",
                " wars",
                "war?",
                "at war",
                "enter war",
                "entered war",
                "into war",
                "invasion",
                "invaded",
                "invade",
                "conflict",
                "fighting",
                "military attack",
                "declare war",
            )
        )

    @classmethod
    def _normalize_geopolitics_route(
        cls,
        user_text: str,
        topic: str | None,
        region: str | None,
    ) -> tuple[str | None, str | None]:
        """
        Fix common LLM mistake: topic=country, region=continent for war questions.
        """
        t_raw = (topic or "").strip()
        r_raw = (region or "").strip()
        if not t_raw or not r_raw:
            return topic, region
        r_lower = r_raw.lower()
        t_lower = t_raw.lower()
        if cls._user_text_implies_war_or_conflict(user_text) and r_lower in cls._GEO_CONTINENT_LIKE:
            if t_lower not in cls._GEO_CONTINENT_LIKE and t_lower not in cls._GEO_WAR_TOPIC_WORDS:
                region_nice = " ".join(w.capitalize() for w in t_raw.split())
                return "war", region_nice
        return topic, region

    @staticmethod
    def _extract_location(text: str) -> str | None:
        text = text.strip()
        lowered = text.lower()
        if "my place" in lowered or "my location" in lowered:
            return None
        patterns = [
            r"weather(?: today)?(?: in| at| for)?\s+(?P<location>.+)",
            r"forecast(?: in| at| for)?\s+(?P<location>.+)",
            r"temperature(?: in| at| for)?\s+(?P<location>.+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, lowered, flags=re.IGNORECASE)
            if match:
                location = match.group("location").strip(" ?.,!")
                return location or None
        return None

    @staticmethod
    def _looks_like_weather_request(text: str) -> bool:
        lowered = text.lower()
        return any(keyword in lowered for keyword in LLMService.WEATHER_KEYWORDS)

    @staticmethod
    def _looks_like_geopolitics_request(text: str) -> bool:
        lowered = text.lower()
        return any(keyword in lowered for keyword in LLMService.GEOPOLITICS_KEYWORDS)

    @staticmethod
    def _voice_friendly_outlet(name: str) -> str:
        """Short natural name for speech (no brackets, fewer URL-like tokens)."""
        s = (name or "").strip() or "News"
        s = re.sub(r"\s*\([^)]*\)\s*", " ", s)
        s = re.sub(r"\.(com|org|net)\s*$", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s+", " ", s).strip()
        return s or "News"

    _GEO_STOPWORDS = frozenset(
        "the a an and or for to in on at as by of is are was were be been being "
        "it its this that these those from with into than then not no yes "
        "us uk eu un nato".split()
    )

    @classmethod
    def _geopolitics_query_tokens(cls, tool_result: dict[str, Any]) -> set[str]:
        """Substantive tokens from topic, region, and NewsAPI query for light relevance."""
        chunks: list[str] = []
        for key in ("topic_input", "region_input", "query_used"):
            v = tool_result.get(key)
            if v and isinstance(v, str) and v.strip():
                chunks.append(v)
        text = " ".join(chunks).lower()
        text = re.sub(r"[^\w\s-]", " ", text)
        words: set[str] = set()
        for w in text.split():
            w = w.strip("-_")
            if len(w) > 2 and w not in cls._GEO_STOPWORDS:
                words.add(w)
        return words

    @classmethod
    def _article_relevance_score(cls, art: dict[str, Any], tokens: set[str]) -> int:
        if not tokens:
            return 1
        blob = f"{art.get('title') or ''} {art.get('description') or ''}".lower()
        return sum(1 for t in tokens if t in blob)

    @classmethod
    def _dedupe_articles(
        cls,
        articles: list[dict[str, Any]],
        max_items: int = 8,
        *,
        tool_result: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for art in articles:
            title = (art.get("title") or "").strip()
            key = re.sub(r"\s+", " ", title.lower())[:120]
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(art)
        tokens = cls._geopolitics_query_tokens(tool_result) if tool_result else set()
        if len(tokens) >= 2 and out:
            scored = [(cls._article_relevance_score(a, tokens), i, a) for i, a in enumerate(out)]
            scored.sort(key=lambda x: (-x[0], x[1]))
            relevant = [a for s, _, a in scored if s > 0]
            if len(relevant) >= 3:
                out = relevant
            elif len(relevant) >= 1:
                # Mix: lead with relevant, fill from original order for context
                tail = [a for a in out if a not in relevant][: max(0, max_items - len(relevant))]
                out = relevant + tail
        return out[:max_items]

    @staticmethod
    def _geopolitics_brief_for_llm(tool_result: dict[str, Any]) -> str:
        """Structured context for the summarizer — not meant to be read aloud verbatim."""
        articles = LLMService._dedupe_articles(
            list(tool_result.get("articles") or []),
            tool_result=tool_result,
        )
        topic = tool_result.get("topic_input") or "general"
        region = tool_result.get("region_input") or "global"
        lines = [
            "Internal briefing for Jarvis (synthesize into one spoken answer; do not read section headers aloud):",
            f"Focus: topic={topic!r}, region={region!r}.",
            f"Distinct stories to consider: {len(articles)}.",
            "",
        ]
        for i, art in enumerate(articles, 1):
            title = (art.get("title") or "").strip()
            desc = (art.get("description") or "").strip()
            desc = re.sub(r"\s+", " ", desc)[:280]
            outlet = LLMService._voice_friendly_outlet(art.get("source_name") or "")
            lines.append(f"[{i}] Outlet: {outlet}")
            lines.append(f"    Title: {title}")
            if desc:
                lines.append(f"    Lead: {desc}")
            lines.append("")
        return "\n".join(lines).strip()

    @staticmethod
    def _looks_like_echoed_geopolitics_brief(text: str) -> bool:
        """True if the model parroted internal labels instead of natural speech."""
        t = (text or "").lower()
        return any(
            phrase in t
            for phrase in (
                "query used",
                "articles returned",
                "outlet:",
                "title:",
                "internal briefing",
                "structured context",
                "article_count=",
            )
        )

    @staticmethod
    def _spoken_fallback_from_articles(tool_result: dict[str, Any]) -> str:
        """If the LLM rephrase fails, still avoid bracket-heavy robot speech."""
        articles = LLMService._dedupe_articles(
            list(tool_result.get("articles") or []),
            max_items=4,
            tool_result=tool_result,
        )
        if not articles:
            return "I found no distinct stories to summarize."
        parts = [
            "Here is a quick scan of what major outlets are reporting. "
            "This is headline-level only, not analysis."
        ]
        for art in articles:
            out = LLMService._voice_friendly_outlet(art.get("source_name") or "")
            title = (art.get("title") or "").strip()
            parts.append(f"{out} reports: {title}.")
        return " ".join(parts)

    @classmethod
    def _history_to_text(cls, history: list[dict[str, str]] | None) -> str:
        """Compact conversation context for follow-up continuity."""
        if not history:
            return ""
        selected = history[-cls._MAX_HISTORY_MESSAGES :]
        lines: list[str] = []
        total = 0
        for item in selected:
            role = (item.get("role") or "user").strip().lower()
            content = " ".join((item.get("content") or "").split())
            if not content:
                continue
            speaker = "User" if role == "user" else "Assistant"
            line = f"{speaker}: {content}"
            if total + len(line) > cls._MAX_HISTORY_CHARS:
                break
            lines.append(line)
            total += len(line)
        if not lines:
            return ""
        logger.debug("history_to_text | lines=%s", lines)
        return "Recent conversation context:\n" + "\n".join(lines)

    @staticmethod
    def _call_ollama(
        system_prompt: str,
        user_prompt: str,
        *,
        json_format: bool = False,
        temperature: float | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": settings.ollama_model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_format:
            payload["format"] = "json"
        if temperature is not None:
            payload["options"] = {"temperature": temperature}
        logger.debug("ollama_request | model=%s json_format=%s", settings.ollama_model, json_format)
        response = requests.post(
            f"{settings.ollama_base_url}/api/chat",
            json=payload,
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()
        return data.get("message", {}).get("content", "").strip()

    @staticmethod
    def _looks_like_model_refusal(text: str) -> bool:
        if not text or len(text) > 500:
            return False
        lower = text.lower()
        return any(
            phrase in lower
            for phrase in (
                "can't answer",
                "cannot answer",
                "i can't help",
                "i cannot help",
                "can't assist",
                "cannot assist",
                "is there anything else",
                "i'm not able to",
                "i am not able to",
            )
        )

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        text = text.strip()
        fence = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", text, re.IGNORECASE)
        if fence:
            text = fence.group(1).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                return json.loads(text[start : end + 1])
            raise

    @classmethod
    def _route_from_keywords(cls, user_text: str) -> dict[str, Any]:
        """When the LLM refuses or returns bad JSON, infer tool from keywords."""
        base = {
            "tool": "none",
            "location": None,
            "topic": None,
            "region": None,
            "needs_clarification": False,
        }
        if cls._looks_like_weather_request(user_text):
            base["tool"] = "weather_recommendation"
            base["location"] = cls._extract_location(user_text)
            return base
        if cls._looks_like_geopolitics_request(user_text):
            base["tool"] = "geopolitics_updates"
            return base
        return base

    @classmethod
    def _merge_routes(
        cls,
        llm_route: dict[str, Any],
        keyword_route: dict[str, Any],
        user_text: str,
    ) -> dict[str, Any]:
        """Prefer LLM when valid; fill gaps or override refusals with keyword routing."""
        out = dict(llm_route)
        if out.get("tool") == "none" and keyword_route.get("tool") != "none":
            out["tool"] = keyword_route["tool"]
            for key in ("location", "topic", "region"):
                if out.get(key) in (None, "") and keyword_route.get(key) not in (None, ""):
                    out[key] = keyword_route[key]
        if out.get("tool") == "weather_recommendation" and not out.get("location"):
            out["location"] = keyword_route.get("location") or cls._extract_location(user_text)
        return out

    @classmethod
    def respond(
        cls,
        user_text: str,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Return the assistant response and any tool metadata."""
        route = cls._route_with_llm(user_text, history=history)
        logger.debug("llm_route | %s", route)
        if route.get("tool") == "weather_recommendation" or cls._looks_like_weather_request(user_text):
            location = route.get("location") or cls._extract_location(user_text)
            if not location:
                logger.info("llm_weather | location missing, asking user")
                return {
                    "reply": "Which city should I check for you?",
                    "tool_used": "weather_recommendation",
                    "tool_payload": None,
                    "tool_result": None,
                }
            logger.info("llm_weather | location=%s", location)
            tool_result = weather_recommendation(location)
            summary = format_weather_summary(tool_result)
            return {
                "reply": cls._rephrase_weather(summary, user_text, history=history),
                "tool_used": "weather_recommendation",
                "tool_payload": {"location": location},
                "tool_result": tool_result,
            }

        if route.get("tool") == "geopolitics_updates" or cls._looks_like_geopolitics_request(user_text):
            topic = route.get("topic")
            region = route.get("region")
            if isinstance(topic, str):
                topic = topic.strip() or None
            if isinstance(region, str):
                region = region.strip() or None
            ht, hr = cls._heuristic_war_country_query(user_text)
            if ht is not None and hr is not None:
                topic, region = ht, hr
            else:
                nt, nr = cls._normalize_geopolitics_route(user_text, topic, region)
                topic, region = nt, nr
            logger.info("llm_geopolitics | topic=%s region=%s", topic, region)
            tool_result = geopolitics_insights(topic=topic, region=region)
            if tool_result.get("ok") and tool_result.get("articles"):
                briefing = cls._geopolitics_brief_for_llm(tool_result)
                return {
                    "reply": cls._rephrase_geopolitics(briefing, user_text, tool_result, history=history),
                    "tool_used": "geopolitics_updates",
                    "tool_payload": {"topic": topic, "region": region},
                    "tool_result": tool_result,
                }
            logger.warning(
                "llm_geopolitics | newsapi_fallback reason=%s",
                tool_result.get("error") or "no_articles",
            )
            return {
                "reply": cls._geopolitics_llm_fallback(
                    topic,
                    region,
                    user_text,
                    tool_result,
                    history=history,
                ),
                "tool_used": "geopolitics_updates",
                "tool_payload": {"topic": topic, "region": region},
                "tool_result": tool_result,
            }

        return {
            "reply": cls._general_reply(user_text, history=history),
            "tool_used": None,
            "tool_payload": None,
            "tool_result": None,
        }

    @classmethod
    def _route_with_llm(
        cls,
        user_text: str,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        keyword_route = cls._route_from_keywords(user_text)
        empty = {
            "tool": "none",
            "location": None,
            "topic": None,
            "region": None,
            "needs_clarification": False,
        }
        system_prompt = (
            "You are an intent classifier inside a voice assistant app. "
            "This is not a request for harmful content. Output a single JSON object only, no other text. "
            "Schema: {\"tool\": string, \"location\": string|null, \"topic\": string|null, "
            "\"region\": string|null, \"needs_clarification\": boolean}. "
            "tool must be exactly one of: \"weather_recommendation\", \"geopolitics_updates\", \"none\". "
            "Rules: "
            "Use \"weather_recommendation\" if the user asks about weather, temperature, rain, forecast, humidity, wind, or climate; "
            "set \"location\" to a city or place name or null. "
            "Use \"geopolitics_updates\" if the user asks about world news, international affairs, diplomacy, NATO, UN, sanctions, "
            "wars, invasions, conflicts, foreign policy, or a country in a news context; "
            "set \"topic\" and/or \"region\" to short strings or null for general global headlines. "
            "IMPORTANT for geopolitics: \"region\" is the country or area the user cares about (e.g. India, Ukraine, Middle East). "
            "\"topic\" is the theme (e.g. war, sanctions, election, trade). "
            "If they ask whether a named country is at war or entered a war, set region to THAT country and topic to \"war\" "
            "or \"conflict\" — do not put the country name only in topic while setting region to a broad continent like Asia "
            "unless they explicitly asked about the whole continent. "
            "Otherwise use \"none\". "
            "needs_clarification is true only if they clearly want weather but gave no place. "
            "Example user: What's the weather in Hyderabad? "
            "Example JSON: {\"tool\":\"weather_recommendation\",\"location\":\"Hyderabad\","
            "\"topic\":null,\"region\":null,\"needs_clarification\":false}"
        )
        history_text = cls._history_to_text(history)

        def _build_router_user_prompt(include_history: bool) -> str:
            if include_history and history_text:
                return f"{history_text}\n\nCurrent user message:\n{user_text}"
            return user_text

        try:
            try:
                raw = cls._call_ollama(
                    system_prompt,
                    _build_router_user_prompt(include_history=True),
                    json_format=True,
                    temperature=0.0,
                )
            except Exception as e:
                logger.debug("ollama router json_format failed, retry plain: %s", e)
                raw = cls._call_ollama(
                    system_prompt,
                    _build_router_user_prompt(include_history=True),
                    json_format=False,
                    temperature=0.0,
                )
            if cls._looks_like_model_refusal(raw):
                logger.warning("llm_route | model returned refusal-like text, using keyword route")
                return keyword_route
            data = cls._parse_json(raw)

            def _null_str(v: Any) -> Any:
                if v is None:
                    return None
                if isinstance(v, str) and not v.strip():
                    return None
                return v.strip() if isinstance(v, str) else v

            tool_val = data.get("tool") or "none"
            if isinstance(tool_val, str):
                tool_val = tool_val.strip()
            llm_route = {
                "tool": tool_val,
                "location": _null_str(data.get("location")),
                "topic": _null_str(data.get("topic")),
                "region": _null_str(data.get("region")),
                "needs_clarification": bool(data.get("needs_clarification")),
            }
            if llm_route["tool"] not in (
                "none",
                "weather_recommendation",
                "geopolitics_updates",
            ):
                llm_route["tool"] = "none"
            return cls._merge_routes(llm_route, keyword_route, user_text)
        except Exception as e:
            # Fallback safety: history can occasionally derail strict JSON output.
            if history_text:
                try:
                    logger.warning("llm_route_parse_failed_with_history: %s, retrying without history", e)
                    raw = cls._call_ollama(
                        system_prompt,
                        _build_router_user_prompt(include_history=False),
                        json_format=True,
                        temperature=0.0,
                    )
                    if not cls._looks_like_model_refusal(raw):
                        data = cls._parse_json(raw)

                        def _null_str(v: Any) -> Any:
                            if v is None:
                                return None
                            if isinstance(v, str) and not v.strip():
                                return None
                            return v.strip() if isinstance(v, str) else v

                        tool_val = data.get("tool") or "none"
                        if isinstance(tool_val, str):
                            tool_val = tool_val.strip()
                        llm_route = {
                            "tool": tool_val,
                            "location": _null_str(data.get("location")),
                            "topic": _null_str(data.get("topic")),
                            "region": _null_str(data.get("region")),
                            "needs_clarification": bool(data.get("needs_clarification")),
                        }
                        if llm_route["tool"] not in ("none", "weather_recommendation", "geopolitics_updates"):
                            llm_route["tool"] = "none"
                        return cls._merge_routes(llm_route, keyword_route, user_text)
                except Exception as e2:
                    logger.warning("llm_route_parse_failed_no_history: %s", e2)
            logger.warning("llm_route_parse_failed: %s, using keyword route", e)
            return keyword_route

    @classmethod
    def _rephrase_weather(
        cls,
        weather_summary: str,
        user_text: str,
        history: list[dict[str, str]] | None = None,
    ) -> str:
        system_prompt = (
            "You are Jarvis. Rephrase the weather result into a short, natural, "
            "voice-friendly response. Do not mention JSON. Keep it concise and helpful."
        )
        history_text = cls._history_to_text(history)
        user_prompt = (
            f"{history_text}\n\nUser asked: {user_text}\nWeather tool result: {weather_summary}"
            if history_text
            else f"User asked: {user_text}\nWeather tool result: {weather_summary}"
        )
        try:
            reply = cls._call_ollama(system_prompt, user_prompt)
            return reply or weather_summary
        except Exception as e:
            logger.warning("llm_rephrase_weather_failed: %s, using raw summary", e)
            return weather_summary

    @classmethod
    def _rephrase_geopolitics(
        cls,
        briefing_text: str,
        user_text: str,
        tool_result: dict[str, Any],
        history: list[dict[str, str]] | None = None,
    ) -> str:
        system_prompt = (
            "You are Jarvis, speaking aloud to the user. "
            "Using ONLY the internal briefing below, deliver one rich, natural geopolitical update. "
            "Rules: "
            "Write as continuous speech only — no bullet lists, no numbers like '1.', no square brackets, "
            "no 'Query used', no 'Articles returned', no 'Outlet:' or 'Title:' labels, no URLs. "
            "Weave sources in naturally (e.g. 'Reuters notes that…', 'According to the Financial Post…'). "
            "Group related angles; skip stories that are clearly off-topic compared to the user's question "
            "(e.g. generic stock-market moves unless they asked about markets). "
            "Synthesize themes, actors, and risks in 5–10 sentences; sound calm and precise. "
            "If coverage conflicts, say so briefly. Do not invent facts or outlets not in the briefing."
        )
        history_text = cls._history_to_text(history)
        user_prompt = (
            f"{history_text}\n\nWhat the user asked: {user_text}\n\n"
            f"Internal briefing (not for direct reading):\n{briefing_text}"
            if history_text
            else f"What the user asked: {user_text}\n\nInternal briefing (not for direct reading):\n{briefing_text}"
        )
        try:
            reply = cls._call_ollama(system_prompt, user_prompt, temperature=0.3)
            reply = (reply or "").strip()
            if not reply or cls._looks_like_echoed_geopolitics_brief(reply):
                return cls._spoken_fallback_from_articles(tool_result)
            return reply
        except Exception as e:
            logger.warning("llm_rephrase_geopolitics_failed: %s", e)
            return cls._spoken_fallback_from_articles(tool_result)

    @classmethod
    def _geopolitics_llm_fallback(
        cls,
        topic: str | None,
        region: str | None,
        user_text: str,
        failed_result: dict[str, Any],
        history: list[dict[str, str]] | None = None,
    ) -> str:
        reason = failed_result.get("error") or "No recent articles returned."
        system_prompt = (
            "You are Jarvis. Live news headlines are unavailable or empty. "
            "Explain that briefly in one sentence, then give a careful analytical overview of the geopolitical "
            "theme implied by the user's topic/region—without claiming specific breaking news, dates, or unnamed "
            "sources. Use general knowledge framing only. 5-7 sentences, voice-friendly, balanced tone."
        )
        history_text = cls._history_to_text(history)
        user_prompt = (
            f"{history_text}\n\n"
            f"User said: {user_text}\n"
            f"Topic hint: {topic or 'general world affairs'}\n"
            f"Region hint: {region or 'global'}\n"
            f"System note: {reason}"
            if history_text
            else (
                f"User said: {user_text}\n"
                f"Topic hint: {topic or 'general world affairs'}\n"
                f"Region hint: {region or 'global'}\n"
                f"System note: {reason}"
            )
        )
        try:
            return cls._call_ollama(system_prompt, user_prompt)
        except Exception as e:
            logger.warning("llm_geopolitics_fallback_failed: %s", e)
            return (
                "I could not reach the live news feed right now, and my offline brief is unavailable. "
                "Please try again in a moment or set NEWS_API_KEY for headline-backed insights."
            )

    @classmethod
    def _general_reply(
        cls,
        user_text: str,
        history: list[dict[str, str]] | None = None,
    ) -> str:
        system_prompt = (
            "You are Jarvis, a concise helpful assistant. Reply naturally in 1-3 sentences. "
            "Be voice-friendly and polite."
        )
        history_text = cls._history_to_text(history)
        user_prompt = (
            f"{history_text}\n\nCurrent user message: {user_text}" if history_text else user_text
        )
        try:
            reply = cls._call_ollama(system_prompt, user_prompt)
            return reply or f"You said: {user_text}"
        except Exception as e:
            logger.warning("llm_general_reply_failed: %s", e)
            return f"You said: {user_text}"
