"""High-level service orchestrating parsing, routing, caching, and AI advice."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from .config import AppConfig
from .amap_client import AMapRoutingClient
from .conversation import ConversationMemory
from .langchain_client import NLQueryParser, ParsedQuery
from .llm_advisor import RouteAdvisor
from .mcp_cache import MCPRouteCache


class RouteService:
    """Coordinates LangChain parsing, AMap routing, caching, and AI reasoning."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.parser = NLQueryParser(
            model_name=config.langchain.model_name,
            temperature=config.langchain.temperature,
            max_tokens=config.langchain.max_tokens,
        )
        self.routing = AMapRoutingClient(
            api_key=config.amap.api_key,
            city=config.amap.city,
            extensions=config.amap.extensions,
            enable_search_fallback=config.insights.enable_search_fallback,
        )
        self.advisor = RouteAdvisor(
            model_name=config.langchain.model_name,
            temperature=min(config.langchain.temperature + 0.2, 0.8),
            max_tokens=min(config.langchain.max_tokens + 256, 1024),
        )
        self.cache = (
            MCPRouteCache(
                ttl_seconds=config.mcp.ttl_seconds,
                max_entries=config.mcp.max_entries,
            )
            if config.mcp.enabled
            else None
        )
        self.memory = ConversationMemory(limit=config.defaults.history_limit)
        self.defaults = config.defaults
        self.insights_cfg = config.insights

    def query(
        self,
        user_input: str,
        *,
        origin_override: Optional[str] = None,
        destination_override: Optional[str] = None,
        session_id: Optional[str] = None,
        preferences_override: Optional[Dict[str, Any]] = None,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        context = self.memory.recall(session_id)
        parsed = self._resolve_query(
            user_input=user_input,
            origin_override=origin_override,
            destination_override=destination_override,
            context=context,
        )

        if preferences_override:
            parsed.preferences.update(preferences_override)

        cache_payload = None
        cache_source = "live"
        if self.cache and not force_refresh:
            cache_payload = self.cache.get(parsed.origin, parsed.destination)
            if cache_payload and not self._preferences_match(cache_payload, parsed.preferences):
                cache_payload = None
        if cache_payload:
            cache_source = "cache"
            bundle = cache_payload.get("bundle", {})
            self._enrich_bundle(bundle)
            analysis = cache_payload.get("analysis", {}) or {}
            if not analysis:
                analysis = self.advisor.recommend(
                    parsed,
                    bundle,
                    context=self._build_context(parsed, bundle),
                )
                if self.cache:
                    cache_payload["analysis"] = analysis
                    cache_payload["generated_at"] = datetime.utcnow().isoformat(timespec="seconds")
                    self.cache.set(parsed.origin, parsed.destination, cache_payload)
        else:
            bundle = self.routing.fetch_bundle(
                parsed.origin,
                parsed.destination,
                include_weather=self.insights_cfg.enable_weather,
                include_traffic=self.insights_cfg.enable_traffic,
            )
            self._enrich_bundle(bundle)
            analysis = self.advisor.recommend(
                parsed,
                bundle,
                context=self._build_context(parsed, bundle),
            )
            if self.cache:
                self.cache.set(
                    parsed.origin,
                    parsed.destination,
                    {
                        "bundle": bundle,
                        "analysis": analysis,
                        "query": {"preferences": parsed.preferences},
                        "generated_at": datetime.utcnow().isoformat(timespec="seconds"),
                    },
                )

        response = {
            "source": cache_source,
            "generated_at": datetime.utcnow().isoformat(timespec="seconds"),
            "origin": bundle.get("origin"),
            "destination": bundle.get("destination"),
            "routes": bundle.get("routes", {}),
            "insights": bundle.get("insights", {}),
            "highlights": bundle.get("highlights", {}),
            "analysis": analysis,
            "defaults": {
                "home_label": self.defaults.home_label,
                "home_address": self.defaults.home_address,
                "home_lnglat": getattr(self.defaults, "home_lnglat", None),
            },
            "query": {
                "origin": parsed.origin,
                "destination": parsed.destination,
                "departure_time": parsed.departure_time,
                "preferences": parsed.preferences,
                "raw": parsed.raw,
            },
        }

        self.memory.remember(
            session_id or "__default__",
            {
                "last_origin": parsed.origin,
                "last_destination": parsed.destination,
                "last_departure_time": parsed.departure_time,
                "last_preferences": parsed.preferences,
            },
        )
        return response

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _resolve_query(
        self,
        user_input: str,
        *,
        origin_override: Optional[str],
        destination_override: Optional[str],
        context: Optional[Dict[str, Any]],
    ) -> ParsedQuery:
        if origin_override and destination_override:
            parsed = ParsedQuery(origin=origin_override, destination=destination_override)
        else:
            parsed = self.parser.parse(user_input, context=context)

        origin = parsed.origin or self.defaults.home_address
        if origin in {self.defaults.home_label, "home", "HOME"}:
            origin = self.defaults.home_address

        destination = parsed.destination or ""
        if not destination:
            raise ValueError("无法识别目的地，请重新输入。")

        return ParsedQuery(
            origin=origin,
            destination=destination,
            departure_time=parsed.departure_time,
            preferences=parsed.preferences,
            raw=parsed.raw,
        )


    def _enrich_bundle(self, bundle: Dict[str, Any]) -> None:
        if not bundle:
            return
        insights = bundle.setdefault("insights", {}) or {}
        routes = bundle.get("routes") or {}

        highlights: Dict[str, Any] = {}
        for mode, options in routes.items():
            if not options:
                continue
            fastest = min(
                options,
                key=lambda opt: (opt.get("duration_seconds") or float("inf"), opt.get("distance_meters") or float("inf")),
            )
            highlights[mode] = {
                "route_id": fastest.get("id"),
                "title": fastest.get("title"),
                "duration_seconds": fastest.get("duration_seconds"),
                "distance_meters": fastest.get("distance_meters"),
            }
        if highlights:
            bundle["highlights"] = highlights

        summary_parts: List[str] = []
        weather = insights.get("weather") or {}
        if weather:
            summary = self._format_weather_summary(weather)
            if summary:
                weather["summary"] = summary
                summary_parts.append(summary)
        traffic = insights.get("traffic") or {}
        if traffic:
            summary = self._format_traffic_summary(traffic)
            if summary:
                traffic["summary"] = summary
                summary_parts.append(summary)
        if summary_parts:
            insights["summary"] = "；".join(summary_parts)
        insights["generated_at"] = datetime.utcnow().isoformat(timespec="seconds")

    def _format_weather_summary(self, weather: Dict[str, Any]) -> Optional[str]:
        condition = weather.get("weather")
        temp = weather.get("temperature")
        wind = weather.get("wind_direction")
        power = weather.get("wind_power")
        humidity = weather.get("humidity")
        parts = []
        if condition:
            parts.append(f"天气{condition}")
        if temp:
            parts.append(f"气温{temp}℃")
        if wind:
            wind_text = f"{wind}风"
            if power:
                wind_text += f"{power}级"
            parts.append(wind_text)
        if humidity:
            parts.append(f"湿度{humidity}%")
        return "，".join(parts) if parts else None

    def _format_traffic_summary(self, traffic: Dict[str, Any]) -> Optional[str]:
        description = traffic.get("description")
        status = traffic.get("status")
        if description and status:
            return f"路况{status}，{description}"
        if description:
            return f"路况提示：{description}"
        if status:
            return f"路况{status}"
        return None

    def _preferences_match(self, cache_payload: Dict[str, Any], preferences: Dict[str, Any]) -> bool:
        cached = cache_payload.get("query", {}).get("preferences", {})
        return json.dumps(cached, sort_keys=True) == json.dumps(preferences, sort_keys=True)

    def _build_context(self, parsed: ParsedQuery, bundle: Dict[str, Any]) -> Dict[str, Any]:
        context: Dict[str, Any] = {
            "generated_at": datetime.utcnow().isoformat(timespec="seconds"),
            "preferences": parsed.preferences,
        }
        insights = bundle.get("insights", {})
        if insights:
            context["insights"] = insights
            summary = insights.get("summary")
            if summary:
                context["insights_summary"] = summary
        highlights = bundle.get("highlights")
        if highlights:
            context["highlights"] = highlights
        context["defaults"] = {
            "home_label": self.defaults.home_label,
            "home_address": self.defaults.home_address,
        }
        return context
