"""Flask application entrypoint."""
from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
try:
    from flask_cors import CORS
except Exception:  # pragma: no cover
    CORS = None  # type: ignore

from .config import load_config
from .route_service import RouteService

FRONTEND_DIR = Path(__file__).resolve().parent.parent / 'frontend'


def create_app() -> Flask:
    config = load_config()
    service = RouteService(config)

    app = Flask(__name__)
    if CORS is not None:
        CORS(app, resources={r"/*": {"origins": "*"}})

    @app.get("/")
    def serve_index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/app.js")
    def serve_app_js():
        return send_from_directory(FRONTEND_DIR, "app.js")

    @app.get("/styles.css")
    def serve_styles():
        return send_from_directory(FRONTEND_DIR, "styles.css")

    @app.get("/healthz")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/config_status")
    def config_status():
        ready = bool(config.amap.api_key)
        payload = {
            "amap_api_key": config.amap.api_key,
            "has_amap_api_key": ready,
            "amap_js_api_key": config.amap.js_api_key or None,
            "langchain_model": config.langchain.model_name,
            "mcp_enabled": config.mcp.enabled,
            "city": config.amap.city,
            "extensions": config.amap.extensions,
            "home_label": config.defaults.home_label,
            "home_address": config.defaults.home_address,
            "home_lnglat": config.defaults.home_lnglat,
            "favorites_key": config.defaults.favorites_key,
            "insights": {
                "weather": config.insights.enable_weather,
                "traffic": config.insights.enable_traffic,
                "search_fallback": config.insights.enable_search_fallback,
            },
        }
        return jsonify({"ready": ready, "config": payload})

    @app.post("/query_route")
    def query_route():
        payload = request.get_json(silent=True) or {}
        user_input = payload.get("query", "")
        origin = payload.get("origin")
        destination = payload.get("destination")
        session_id = payload.get("session_id")
        preferences = payload.get("preferences") or {}
        force_refresh = bool(payload.get("force_refresh", False))

        if not user_input and not (origin and destination):
            return jsonify({"error": "请提供查询语句，或同时提供起点和终点。"}), 400

        try:
            result = service.query(
                user_input=user_input or f"{origin} 到 {destination}",
                origin_override=origin,
                destination_override=destination,
                session_id=session_id,
                preferences_override=preferences,
                force_refresh=force_refresh,
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 502
        except Exception:
            return jsonify({"error": "服务器出现暂时问题，请稍后再试。"}), 500
        return jsonify(result)

    return app


if __name__ == "__main__":
    flask_app = create_app()
    flask_app.run(host="0.0.0.0", port=5000, debug=True)

