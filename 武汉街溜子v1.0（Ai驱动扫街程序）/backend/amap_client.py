"""AMap routing API client supporting multi-modal travel and insights."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)


@dataclass
class Location:
    name: str
    coord: str
    address: Optional[str] = None
    adcode: Optional[str] = None
    source: str = "poi"


class AMapRoutingClient:
    """Wrapper around AMap directions, POI search, weather, and traffic APIs."""

    GEOCODE_ENDPOINT = "https://restapi.amap.com/v3/geocode/geo"
    PLACE_ENDPOINT = "https://restapi.amap.com/v3/place/text"
    TRANSIT_ENDPOINT = "https://restapi.amap.com/v3/direction/transit/integrated"
    DRIVING_ENDPOINT = "https://restapi.amap.com/v3/direction/driving"
    WALKING_ENDPOINT = "https://restapi.amap.com/v3/direction/walking"
    RIDING_ENDPOINT = "https://restapi.amap.com/v4/direction/bicycling"
    WEATHER_ENDPOINT = "https://restapi.amap.com/v3/weather/weatherInfo"
    TRAFFIC_ENDPOINT = "https://restapi.amap.com/v3/traffic/status/rectangle"

    def __init__(
        self,
        api_key: str,
        city: str = "Wuhan",
        extensions: str = "all",
        enable_search_fallback: bool = False,
    ) -> None:
        self.api_key = api_key
        city_name, city_code = self._normalise_city(city)
        self.city = city_name
        self.city_code = city_code
        self.extensions = extensions
        self.enable_search_fallback = enable_search_fallback
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Place helpers
    # ------------------------------------------------------------------
    def resolve_location(self, query: str) -> Location:
        location = self.search_place(query)
        if location:
            return location
        if self.enable_search_fallback:
            fallback = self._search_with_playwright(query)
            if fallback:
                return fallback
        logger.debug("POI fallback to geocode for %s", query)
        return self.geocode(query)

    def search_place(self, keyword: str) -> Optional[Location]:
        params = {
            "key": self.api_key,
            "keywords": keyword,
        }
        if self.city_code or self.city:
            params["city"] = self.city_code or self.city
            params["citylimit"] = "true"
        else:
            params["citylimit"] = "false"
        data = self._call_json(self.PLACE_ENDPOINT, params)
        pois = data.get("pois") or []
        if not pois:
            return None
        poi = pois[0]
        location = poi.get("location") or ""
        if not location or "," not in location:
            return None
        return Location(
            name=poi.get("name") or keyword,
            coord=location,
            address=poi.get("address") or poi.get("adname"),
            adcode=poi.get("adcode"),
            source="poi",
        )

    def geocode(self, place: str) -> Location:
        params = {"key": self.api_key, "address": place}
        if self.city_code or self.city:
            params["city"] = self.city_code or self.city
        data = self._call_json(self.GEOCODE_ENDPOINT, params)
        geocodes = data.get("geocodes") or []
        if not geocodes:
            raise ValueError(f"无法解析地点“{place}”，请尝试输入更详细的地名。")
        geo = geocodes[0]
        return Location(
            name=place,
            coord=geo.get("location"),
            address=geo.get("formatted_address"),
            adcode=geo.get("adcode"),
            source="geocode",
        )

    def _search_with_playwright(self, keyword: str) -> Optional[Location]:
        if not self.enable_search_fallback:
            return None
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            return None
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(f"https://www.amap.com/search?query={keyword}", wait_until="networkidle", timeout=15000)
                locator = page.locator(".poibox[data-index='0']")
                if locator.count() == 0:
                    browser.close()
                    return None
                name = locator.locator(".poi-name").first.inner_text(timeout=5000)
                coord = locator.get_attribute("data-location")
                address = locator.locator(".poi-addr").first.inner_text(timeout=5000)
                browser.close()
        except Exception as exc:
            logger.debug("Playwright search failed: %s", exc)
            return None
        if not coord or "," not in coord:
            return None
        return Location(name=name or keyword, coord=coord, address=address, source="playwright")

    # ------------------------------------------------------------------
    # Weather & traffic insights
    # ------------------------------------------------------------------
    def weather_now(self, *, adcode: Optional[str] = None) -> Optional[Dict[str, Any]]:
        params = {
            "key": self.api_key,
            "city": adcode or self.city_code or self.city,
            "extensions": "base",
        }
        data = self._call_json(self.WEATHER_ENDPOINT, params)
        lives = data.get("lives") or []
        if not lives:
            return None
        live = lives[0]
        return {
            "weather": live.get("weather"),
            "temperature": live.get("temperature"),
            "wind_direction": live.get("winddirection"),
            "wind_power": live.get("windpower"),
            "humidity": live.get("humidity"),
            "report_time": live.get("reporttime"),
        }

    def traffic_status(self, origin: str, destination: str) -> Optional[Dict[str, Any]]:
        try:
            rectangle = self._build_rectangle(origin, destination)
        except ValueError:
            return None
        params = {
            "key": self.api_key,
            "rectangle": rectangle,
        }
        data = self._call_json(self.TRAFFIC_ENDPOINT, params)
        traffic = data.get("trafficinfo") or {}
        if not traffic:
            return None
        evaluation = traffic.get("evaluation", {})
        return {
            "status": evaluation.get("status"),
            "description": evaluation.get("description"),
            "congested": evaluation.get("congested"),
            "roads": traffic.get("roads"),
        }

    # ------------------------------------------------------------------
    # Routing bundle
    # ------------------------------------------------------------------
    def fetch_bundle(
        self,
        origin_query: str,
        destination_query: str,
        *,
        include_weather: bool = True,
        include_traffic: bool = True,
    ) -> Dict[str, Any]:
        origin = self.resolve_location(origin_query)
        destination = self.resolve_location(destination_query)

        origin_coord = origin.coord
        destination_coord = destination.coord

        bundle: Dict[str, Any] = {
            "origin": origin.__dict__,
            "destination": destination.__dict__,
            "routes": {
                "transit": self._fetch_transit(origin_coord, destination_coord),
                "driving": self._fetch_driving(origin_coord, destination_coord),
                "walking": self._fetch_walking(origin_coord, destination_coord),
                "riding": self._fetch_riding(origin_coord, destination_coord),
            },
            "insights": {},
        }
        if include_weather:
            try:
                bundle["insights"]["weather"] = self.weather_now(adcode=destination.adcode or self.city_code or self.city)
            except RuntimeError as exc:
                logger.warning("Weather fetch failed: %s", exc)
        if include_traffic:
            try:
                bundle["insights"]["traffic"] = self.traffic_status(origin_coord, destination_coord)
            except RuntimeError as exc:
                logger.warning("Traffic fetch failed: %s", exc)
        return bundle

    # ------------------------------------------------------------------
    # Mode-specific helpers
    # ------------------------------------------------------------------
    def _fetch_transit(self, origin: str, destination: str) -> List[Dict[str, Any]]:
        params = {
            "key": self.api_key,
            "extensions": self.extensions,
            "origin": origin,
            "destination": destination,
            "strategy": 5,
        }
        if self.city:
            params["city"] = self.city
        data = self._call_json(self.TRANSIT_ENDPOINT, params)
        transits = data.get("route", {}).get("transits", [])
        return self._normalise_transit(transits)

    def _fetch_driving(self, origin: str, destination: str) -> List[Dict[str, Any]]:
        params = {
            "key": self.api_key,
            "origin": origin,
            "destination": destination,
            "extensions": self.extensions,
            "show_fields": "cost",
        }
        data = self._call_json(self.DRIVING_ENDPOINT, params)
        paths = data.get("route", {}).get("paths", [])
        return self._normalise_path("driving", paths)

    def _fetch_walking(self, origin: str, destination: str) -> List[Dict[str, Any]]:
        params = {
            "key": self.api_key,
            "origin": origin,
            "destination": destination,
        }
        data = self._call_json(self.WALKING_ENDPOINT, params)
        paths = data.get("route", {}).get("paths", [])
        return self._normalise_path("walking", paths)

    def _fetch_riding(self, origin: str, destination: str) -> List[Dict[str, Any]]:
        params = {
            "key": self.api_key,
            "origin": origin,
            "destination": destination,
        }
        data = self._call_json(self.RIDING_ENDPOINT, params, root_key="data")
        paths = data.get("paths", []) if isinstance(data, dict) else []
        return self._normalise_path("riding", paths)

    # ------------------------------------------------------------------
    # Normalisers
    # ------------------------------------------------------------------
    def _normalise_transit(self, transits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for idx, transit in enumerate(transits):
            segments = [self._normalise_transit_segment(seg) for seg in transit.get("segments", [])]
            filtered = [seg for seg in segments if seg]
            results.append(
                {
                    "id": f"transit-{idx}",
                    "mode": "transit",
                    "title": f"\u516c\u5171\u4ea4\u901a\u65b9\u6848 {idx + 1}",
                    "duration_seconds": self._safe_int(transit.get("duration")),
                    "distance_meters": self._safe_int(transit.get("distance")),
                    "walking_distance": self._safe_int(transit.get("walking_distance")),
                    "cost": self._safe_float(transit.get("cost")),
                    "segments": filtered,
                    "transfers": max(len([seg for seg in filtered if seg.get("mode") in {"bus", "railway"}]) - 1, 0),
                    "night_flag": transit.get("nightflag") == "1",
                    "raw": transit,
                }
            )
        return results

    def _normalise_transit_segment(self, segment: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not segment:
            return None
        if segment.get("bus") and segment["bus"].get("buslines"):
            line = segment["bus"]["buslines"][0]
            return {
                "mode": "bus",
                "name": line.get("name"),
                "departure": line.get("departure_stop", {}).get("name"),
                "arrival": line.get("arrival_stop", {}).get("name"),
                "via_num": line.get("via_num"),
                "duration_seconds": self._safe_int(line.get("duration")),
                "distance_meters": self._safe_int(line.get("distance")),
                "polyline": line.get("polyline"),
            }
        if segment.get("railway"):
            railway = segment["railway"]
            return {
                "mode": "railway",
                "name": railway.get("name"),
                "departure": railway.get("departure_station", {}).get("name"),
                "arrival": railway.get("arrival_station", {}).get("name"),
                "duration_seconds": self._safe_int(railway.get("time")),
                "distance_meters": self._safe_int(railway.get("distance")),
                "polyline": railway.get("polyline"),
            }
        if segment.get("walking"):
            walking = segment["walking"]
            return {
                "mode": "walk",
                "duration_seconds": self._safe_int(walking.get("duration")),
                "distance_meters": self._safe_int(walking.get("distance")),
                "polyline": walking.get("polyline"),
            }
        if segment.get("taxi"):
            taxi = segment["taxi"]
            return {
                "mode": "taxi",
                "distance_meters": self._safe_int(taxi.get("distance")),
                "duration_seconds": self._safe_int(taxi.get("duration")),
                "fare": self._safe_float(taxi.get("total_fare")),
            }
        return None

    def _normalise_path(self, mode: str, paths: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for idx, path in enumerate(paths):
            steps: List[Dict[str, Any]] = []
            for step in path.get("steps", []):
                instruction = step.get("instruction")
                if isinstance(instruction, list):
                    instruction = " / ".join(instruction)
                steps.append(
                    {
                        "instruction": instruction,
                        "road": step.get("road"),
                        "action": step.get("action"),
                        "assistant_action": step.get("assistant_action"),
                        "distance_meters": self._safe_int(step.get("distance")),
                        "duration_seconds": self._safe_int(step.get("duration")),
                        "polyline": step.get("polyline"),
                    }
                )
            results.append(
                {
                    "id": f"{mode}-{idx}",
                    "mode": mode,
                    "title": f"{self._mode_title(mode)}方案 {idx + 1}",
                    "duration_seconds": self._safe_int(path.get("duration")),
                    "distance_meters": self._safe_int(path.get("distance")),
                    "tolls": self._safe_float(path.get("tolls")),
                    "toll_distance": self._safe_int(path.get("toll_distance")),
                    "taxi_cost": self._safe_float(path.get("taxi_cost")),
                    "steps": steps,
                    "polyline": path.get("polyline"),
                    "raw": path,
                }
            )
        return results

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------
    def _mode_title(self, mode: str) -> str:
        return {
            "driving": "驾车",
            "walking": "步行",
            "riding": "骑行",
        }.get(mode, "公共交通")

    def _build_rectangle(self, origin: str, destination: str) -> str:
        lng1, lat1 = self._split_coord(origin)
        lng2, lat2 = self._split_coord(destination)
        west, east = sorted((lng1, lng2))
        south, north = sorted((lat1, lat2))
        padding = 0.03
        west -= padding
        east += padding
        south -= padding
        north += padding
        return f"{west:.6f},{south:.6f};{east:.6f},{north:.6f}"

    def _split_coord(self, coord: str) -> Tuple[float, float]:
        if not coord or "," not in coord:
            raise ValueError("Invalid coordinate")
        lng, lat = coord.split(",", 1)
        return float(lng), float(lat)

    def _call_json(self, endpoint: str, params: Dict[str, Any], *, root_key: Optional[str] = None) -> Dict[str, Any]:
        try:
            response = self._session.get(endpoint, params=params, timeout=15)
            response.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError(f"高德地图接口请求失败: {exc}") from exc
        data = response.json()
        if root_key:
            data = data.get(root_key, {})
        status = data.get("status")
        if status not in (None, "1"):
            info = data.get("info") or "unknown error"
            raise RuntimeError(f"高德地图接口返回错误: {info}")
        return data

    def _safe_int(self, value: Any) -> Optional[int]:
        try:
            if value in (None, ""):
                return None
            return int(float(value))
        except (TypeError, ValueError):
            return None

    def _safe_float(self, value: Any) -> Optional[float]:
        try:
            if value in (None, ""):
                return None
            return float(value)
        except (TypeError, ValueError):
            return None

    def _normalise_city(self, value: Optional[str]) -> Tuple[str, Optional[str]]:
        if not value:
            return "", None
        candidate = value.strip()
        if not candidate:
            return "", None
        lowered = candidate.lower()
        if lowered in {"wuhan", "wuhan shi"}:
            return "武汉", "420100"
        if candidate.isdigit():
            return "", candidate
        if candidate.endswith("市") and len(candidate) > 1:
            return candidate[:-1], None
        return candidate, None

