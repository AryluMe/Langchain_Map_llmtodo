"""LLM-powered advisor to recommend and explain transit options."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_deepseek import ChatDeepSeek
from pydantic import BaseModel, Field

from .langchain_client import ParsedQuery


class ChoiceModel(BaseModel):
    mode: str = Field(description="route mode: transit/driving/walking/riding")
    route_id: str = Field(description="identifier of the recommended route")
    title: str = Field(description="short Chinese title")
    reason: str = Field(description="reason for recommendation")


class AdvisorModel(BaseModel):
    overview: str = Field(description="Chinese summary of available choices")
    recommended: List[ChoiceModel] = Field(default_factory=list)
    cautions: Optional[str] = Field(default=None)
    suggested_departure: Optional[str] = Field(default=None)


class RouteAdvisor:
    """Generate human-friendly guidance using DeepSeek."""

    def __init__(
        self,
        model_name: str = "deepseek-chat",
        temperature: float = 0.25,
        max_tokens: int = 640,
    ) -> None:
        self.model_name = model_name
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._chain = None
        self._parser: Optional[PydanticOutputParser] = None
        self._chain_error: Optional[str] = None

    def _ensure_chain(self) -> None:
        if self._chain is not None or self._chain_error is not None:
            return
        try:
            parser = PydanticOutputParser(pydantic_object=AdvisorModel)
            prompt = ChatPromptTemplate.from_messages(
                [
                    (
                        "system",
                        "你是武汉城市出行顾问。结合提供的路线、天气、路况、用户偏好，给出中文总结、"
                        "2-4 个推荐方案以及注意事项。若有拥堵或天气影响，请提醒用户。"
                        "输出 JSON，结构需要匹配: {format_instructions}",
                    ),
                    (
                        "human",
                        "用户查询: {query}\n候选路线: {routes}\n洞察数据: {insights}\n偏好: {preferences}\n上下文: {context}",
                    ),
                ]
            )
            llm = ChatDeepSeek(
                model=self.model_name,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            self._parser = parser
            self._chain = prompt | llm | parser
        except Exception as exc:
            self._chain_error = str(exc)
            self._chain = None

    def recommend(
        self,
        parsed_query: ParsedQuery,
        bundle: Dict[str, Any],
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self._ensure_chain()
        summary = self._build_route_summary(bundle)
        insights = bundle.get("insights", {})
        preferences = parsed_query.preferences or {}
        query_payload = {
            "origin": parsed_query.origin,
            "destination": parsed_query.destination,
            "departure_time": parsed_query.departure_time,
        }

        if self._chain is not None and self._parser is not None:
            try:
                response = self._chain.invoke(
                    {
                        "query": json.dumps(query_payload, ensure_ascii=False),
                        "routes": summary,
                        "insights": json.dumps(insights, ensure_ascii=False),
                        "preferences": json.dumps(preferences, ensure_ascii=False),
                        "context": json.dumps(context or {}, ensure_ascii=False),
                        "format_instructions": self._parser.get_format_instructions(),
                    }
                )
                data = response.model_dump()
                return {
                    "overview": data.get("overview"),
                    "recommended": [choice.model_dump() for choice in data.get("recommended", [])],
                    "cautions": data.get("cautions"),
                    "suggested_departure": data.get("suggested_departure"),
                    "llm_source": "deepseek",
                }
            except Exception as exc:
                self._chain_error = str(exc)

        return self._fallback(bundle, insights)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _build_route_summary(self, bundle: Dict[str, Any], limit: int = 3) -> str:
        lines: List[str] = []
        for mode, options in (bundle.get("routes") or {}).items():
            for option in options[:limit]:
                duration = self._format_minutes(option.get("duration_seconds"))
                distance = self._format_km(option.get("distance_meters"))
                cost = option.get("cost") or option.get("taxi_cost") or option.get("tolls")
                cost_str = "费用未知"
                if isinstance(cost, (int, float)):
                    cost_str = f"费用约 {cost:.1f} 元"
                highlight = self._extract_highlight(mode, option)
                lines.append(
                    f"{option.get('id')} | 模式:{mode} | 时长:{duration} | 距离:{distance} | {cost_str} | 要点:{highlight}"
                )
        return "\n".join(lines) or "无可用路线"

    def _extract_highlight(self, mode: str, option: Dict[str, Any]) -> str:
        if mode == "transit":
            names = [seg.get("name") for seg in option.get("segments", []) if seg.get("mode") == "bus"]
            if names:
                return " -> ".join(names[:3])
        steps = option.get("steps", [])
        if steps:
            return steps[0].get("instruction", "路线开始")
        return "路线可用"

    def _fallback(self, bundle: Dict[str, Any], insights: Dict[str, Any]) -> Dict[str, Any]:
        recommendations: List[Dict[str, Any]] = []
        for mode, options in (bundle.get("routes") or {}).items():
            if not options:
                continue
            fastest = min(options, key=lambda opt: opt.get("duration_seconds") or float("inf"))
            recommendations.append(
                {
                    "mode": mode,
                    "route_id": fastest.get("id"),
                    "title": f"{self._mode_title(mode)}优选",
                    "reason": "基于时长的快速方案",
                }
            )
        overview = "已为您挑选各出行方式的快速路线，请结合实时情况选择。"
        traffic = insights.get("traffic", {})
        if traffic.get("description"):
            overview += " " + traffic["description"]
        return {
            "overview": overview,
            "recommended": recommendations,
            "cautions": None,
            "suggested_departure": None,
            "llm_source": "fallback",
        }

    def _mode_title(self, mode: str) -> str:
        return {
            "transit": "公交/地铁",
            "driving": "驾车",
            "walking": "步行",
            "riding": "骑行",
        }.get(mode, mode)

    def _format_minutes(self, seconds: Optional[int]) -> str:
        if not seconds:
            return "未知"
        minutes = round(seconds / 60)
        if minutes < 60:
            return f"{minutes} 分钟"
        hours = minutes // 60
        remain = minutes % 60
        return f"{hours} 小时 {remain} 分"

    def _format_km(self, meters: Optional[int]) -> str:
        if not meters and meters != 0:
            return "未知"
        if meters < 1000:
            return f"{meters} 米"
        return f"{meters / 1000:.2f} 公里"
