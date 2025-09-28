"""LangChain wrapper to interpret natural language transit queries."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class ParsedQuery:
    origin: str
    destination: str
    departure_time: Optional[str] = None
    preferences: Dict[str, Any] = field(default_factory=dict)
    raw: Optional[Dict[str, Any]] = None


class NLQueryParser:
    """Parse natural language requests into structured query objects."""

    def __init__(
        self,
        model_name: str = "deepseek-chat",
        temperature: float = 0.0,
        max_tokens: int = 256,
    ) -> None:
        self.model_name = model_name
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._chain = None
        self._chain_error: Optional[str] = None
        self._parser = None

    def _ensure_chain(self) -> None:
        if self._chain is not None or self._chain_error is not None:
            return

        try:
            from langchain_core.prompts import ChatPromptTemplate
            from langchain_core.output_parsers import PydanticOutputParser
            from langchain_deepseek import ChatDeepSeek
            from pydantic import BaseModel, Field

            class QuerySchema(BaseModel):
                origin: str = Field(description="start location in Wuhan")
                destination: str = Field(description="destination location in Wuhan")
                departure_time: Optional[str] = Field(
                    default=None,
                    description="desired departure time in natural language",
                )
                preferences: Dict[str, Any] = Field(
                    default_factory=dict,
                    description="user preferences such as fastest, few_transfers, walk_less",
                )
                notes: Optional[str] = Field(default=None, description="extra interpretation")

            parser = PydanticOutputParser(pydantic_object=QuerySchema)

            prompt = ChatPromptTemplate.from_messages(
                [
                    (
                        "system",
                        "你是武汉城市出行规划师，请将用户指令解析为起点、终点、可选的出发时间，以及偏好词典（可用键：fastest、few_transfers、low_cost、walk_less、drive、bike、metro_first、weather_safe、scenic）。"
                        "务必返回中文地名，如提供上下文 {context} 请充分利用。\n"
                        "请严格按照指定格式返回 JSON。\n{format_instructions}",
                    ),
                    ("human", "用户输入: {input}"),
                ]
            )

            llm = ChatDeepSeek(
                model=self.model_name,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )

            self._chain = prompt | llm | parser
            self._parser = parser
        except Exception as exc:  # LLM chain not available
            self._chain_error = str(exc)
            self._chain = None

    def parse(self, user_input: str, context: Optional[Dict[str, Any]] = None) -> ParsedQuery:
        text = (user_input or "").strip()
        if not text and not context:
            raise ValueError("Query text may not be empty.")

        self._ensure_chain()
        if self._chain is not None and self._parser is not None:
            try:
                response = self._chain.invoke(
                    {
                        "input": text,
                        "context": json.dumps(context or {}, ensure_ascii=False),
                        "format_instructions": self._parser.get_format_instructions(),
                    }
                )
                payload = response.model_dump() if hasattr(response, "model_dump") else dict(response)
                origin = (payload.get("origin") or "").strip()
                destination = (payload.get("destination") or "").strip()
                departure = (payload.get("departure_time") or "").strip() or None
                preferences = payload.get("preferences") or {}
                if not origin or not destination:
                    raise ValueError("缺少起点或终点信息")
                parsed = ParsedQuery(
                    origin=origin,
                    destination=destination,
                    departure_time=departure,
                    preferences=preferences,
                    raw=payload,
                )
                return self._merge_with_context(parsed, context)
            except Exception:
                # Fall back to rule-based parsing if the LLM call fails
                pass

        parsed = self._rule_based_parse(text)
        if parsed is None:
            raise ValueError("无法判断出发点和目的地，请补充更明确的地名。")
        return self._merge_with_context(parsed, context)

    def _merge_with_context(
        self,
        parsed: ParsedQuery,
        context: Optional[Dict[str, Any]] = None,
    ) -> ParsedQuery:
        if not context:
            return parsed
        origin = parsed.origin or context.get("last_origin") or parsed.origin
        destination = parsed.destination or context.get("last_destination") or parsed.destination
        preferences = {**context.get("last_preferences", {}), **(parsed.preferences or {})}
        return ParsedQuery(
            origin=origin,
            destination=destination,
            departure_time=parsed.departure_time or context.get("last_departure_time"),
            preferences=preferences,
            raw=parsed.raw,
        )

    def _rule_based_parse(self, text: str) -> Optional[ParsedQuery]:
        separators = [
            r"(?:从|自)",
            r"到",
            r"(?:前往|去)",
            r"->",
            r"→",
            r"-",
            r"至",
            r"to",
        ]
        pattern = rf"(?:{'|'.join(separators)})"
        match = re.search(
            rf"^(?:从|自)?\s*(?P<origin>.+?)\s*(?:{pattern})\s*(?P<destination>.+)$",
            text,
        )
        if match:
            origin = match.group("origin").strip()
            destination = match.group("destination").strip()
            if origin and destination:
                return ParsedQuery(origin=origin, destination=destination)

        tokens = [token.strip() for token in re.split(r"[,，;；]", text) if token.strip()]
        if len(tokens) == 2:
            return ParsedQuery(origin=tokens[0], destination=tokens[1])
        return None
