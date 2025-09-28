"""Configuration utilities for the Wuhan transit application."""
from __future__ import annotations

import os
from dotenv import load_dotenv
from dataclasses import dataclass


@dataclass(frozen=True)
class AMapConfig:
    api_key: str
    city: str = "420100"
    extensions: str = "all"
    js_api_key: str | None = None


@dataclass(frozen=True)
class LangChainConfig:
    model_name: str = "deepseek-chat"
    temperature: float = 0.0
    max_tokens: int = 256


@dataclass(frozen=True)
class MCPConfig:
    enabled: bool = True
    ttl_seconds: int = 3600
    max_entries: int = 128


@dataclass(frozen=True)
class DefaultsConfig:
    home_label: str = "家"
    home_address: str = "武汉天地"
    home_lnglat: str = "114.309000,30.605000"
    history_limit: int = 10
    favorites_key: str = "wuhan-favorites"


@dataclass(frozen=True)
class InsightsConfig:
    enable_weather: bool = True
    enable_traffic: bool = True
    enable_search_fallback: bool = False


@dataclass(frozen=True)
class AppConfig:
    amap: AMapConfig
    langchain: LangChainConfig
    mcp: MCPConfig
    defaults: DefaultsConfig
    insights: InsightsConfig


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "off", "no"}


def load_config() -> AppConfig:
    # Load .env for local development if present
    load_dotenv()
    api_key = os.getenv("AMAP_API_KEY", "")
    if not api_key:
        raise ValueError("Missing required AMAP_API_KEY environment variable.")

    amap_cfg = AMapConfig(
        api_key=api_key,
        city=os.getenv("AMAP_CITY", "Wuhan"),
        extensions=os.getenv("AMAP_EXTENSIONS", "all"),
        js_api_key=os.getenv("AMAP_JS_API_KEY") or None,
    )

    langchain_cfg = LangChainConfig(
        model_name=os.getenv("LANGCHAIN_MODEL_NAME", LangChainConfig.model_name),
        temperature=_env_float("LANGCHAIN_TEMPERATURE", LangChainConfig.temperature),
        max_tokens=_env_int("LANGCHAIN_MAX_TOKENS", LangChainConfig.max_tokens),
    )

    mcp_cfg = MCPConfig(
        enabled=_env_bool("MCP_ENABLED", MCPConfig.enabled),
        ttl_seconds=_env_int("MCP_TTL_SECONDS", MCPConfig.ttl_seconds),
        max_entries=_env_int("MCP_MAX_ENTRIES", MCPConfig.max_entries),
    )

    defaults_cfg = DefaultsConfig(
        home_label=os.getenv("DEFAULT_HOME_LABEL", DefaultsConfig.home_label),
        home_address=os.getenv("DEFAULT_HOME_ADDRESS", DefaultsConfig.home_address),
        home_lnglat=os.getenv("DEFAULT_HOME_LNGLAT", DefaultsConfig.home_lnglat),
        history_limit=_env_int("DIALOG_HISTORY_LIMIT", DefaultsConfig.history_limit),
        favorites_key=os.getenv("FAVORITES_STORAGE_KEY", DefaultsConfig.favorites_key),
    )

    insights_cfg = InsightsConfig(
        enable_weather=_env_bool("INSIGHTS_ENABLE_WEATHER", True),
        enable_traffic=_env_bool("INSIGHTS_ENABLE_TRAFFIC", True),
        enable_search_fallback=_env_bool("INSIGHTS_ENABLE_SEARCH_FALLBACK", False),
    )

    return AppConfig(
        amap=amap_cfg,
        langchain=langchain_cfg,
        mcp=mcp_cfg,
        defaults=defaults_cfg,
        insights=insights_cfg,
    )
