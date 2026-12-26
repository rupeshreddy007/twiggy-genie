"""The only file that knows which model provider Genie uses."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from google import genai
from google.genai import types

from .config import settings


@dataclass
class Usage:
    input: int = 0
    cached: int = 0
    output: int = 0

    def add(self, other: "Usage") -> None:
        self.input += other.input
        self.cached += other.cached
        self.output += other.output


@dataclass
class ToolUse:
    name: str
    args: dict[str, Any]
    id: str | None = None


@dataclass
class Reply:
    """A finished model step. `raw` goes back into the history exactly as it came."""

    text: str = ""
    calls: list[ToolUse] = field(default_factory=list)
    raw: Any = None
    usage: Usage = field(default_factory=Usage)


class LLM(Protocol):
    def user(self, text: str) -> Any: ...
    def model(self, text: str) -> Any: ...
    def results(self, results: list[tuple[ToolUse, dict]]) -> Any: ...
    def step(
        self, system: str, history: list, tools: list[dict], force: str | None = None
    ) -> AsyncIterator[str | Reply]:
        """Yields text as it arrives, then one Reply. With no tools, the model can only talk."""


class Gemini:
    def __init__(self) -> None:
        self.client = genai.Client(api_key=settings.gemini_api_key)

    def user(self, text: str) -> types.Content:
        return types.Content(role="user", parts=[types.Part(text=text)])

    def model(self, text: str) -> types.Content:
        return types.Content(role="model", parts=[types.Part(text=text)])

    def results(self, results: list[tuple[ToolUse, dict]]) -> types.Content:
        return types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(id=c.id, name=c.name, response=body)
                )
                for c, body in results
            ],
        )

    async def step(self, system, history, tools, force=None):
        calling = (
            types.FunctionCallingConfig(mode="ANY", allowed_function_names=[force])
            if force
            else types.FunctionCallingConfig(mode="AUTO")
        )
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=tools and [
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=t["name"], description=t["description"],
                            parameters_json_schema=t["schema"],
                        )
                        for t in tools
                    ]
                )
            ],
            tool_config=types.ToolConfig(function_calling_config=calling) if tools else None,
            thinking_config=types.ThinkingConfig(thinking_level=settings.gemini_thinking),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        reply, parts = Reply(), []
        stream = await self.client.aio.models.generate_content_stream(
            model=settings.gemini_model, contents=history, config=config
        )
        async for chunk in stream:
            if u := chunk.usage_metadata:  # running totals: the last one counts
                reply.usage = Usage(
                    u.prompt_token_count or 0, u.cached_content_token_count or 0,
                    (u.candidates_token_count or 0) + (u.thoughts_token_count or 0),
                )
            content = chunk.candidates[0].content if chunk.candidates else None
            for part in (content.parts if content else None) or []:
                parts.append(part)  # untouched, so thought signatures survive
                if part.function_call:
                    f = part.function_call
                    reply.calls.append(ToolUse(f.name, dict(f.args or {}), f.id))
                elif part.text and not part.thought:
                    reply.text += part.text
                    yield part.text
        reply.raw = types.Content(role="model", parts=parts)
        yield reply
