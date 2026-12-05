"""Explicit provider-independent Chat Completions adapter for local agent runs."""

from __future__ import annotations

import hashlib
import os
from urllib.parse import urlparse

from .backends import DeepSeekBackend, _process_result, subprocess_environment
from .contracts import ContractError
from .workspace_observation import run_workspace_observation


OPENAI_HOST = "api.openai.com"
# Reasoning tokens count against the completion limit; 4096 left gpt-5.5 with empty answers.
OPENAI_MIN_COMPLETION_TOKENS = 16_000


def _openai_tool(tool: dict) -> dict:
    """OpenAI strict mode demands every property in 'required'; relax only tools with optional fields."""
    function = tool.get("function", {})
    parameters = function.get("parameters", {})
    if not function.get("strict") or set(parameters.get("required", [])) == set(parameters.get("properties", {})):
        return tool
    return {**tool, "function": {**function, "strict": False}}


class ApiBackend(DeepSeekBackend):
    """Reuse bounded tool execution without inheriting DeepSeek credentials."""

    # One malformed final report after real tool work gets one repair request instead of
    # throwing the finished work away.
    repair_structured_report = True
    supported_tools = DeepSeekBackend.supported_tools | {"inspect_git"}

    @staticmethod
    def _tool_specs(sandbox: str = "read-only") -> list[dict]:
        return DeepSeekBackend._tool_specs(sandbox) + [{
            "type": "function", "function": {
                "name": "inspect_git",
                "description": "Read actual Git status and diff HEAD for the workspace root. No mutation. Reports unavailable or truncated evidence explicitly.",
                "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
                "strict": True,
            },
        }]

    def _run_tool(self, name: str, arguments: dict, context: dict, timeout: float) -> str:
        if name != "inspect_git":
            return super()._run_tool(name, arguments, context, timeout)
        if name not in self.allowed_tools or arguments or timeout <= 0:
            raise ContractError("Invalid Git inspection request.")
        return run_workspace_observation(
            name, arguments, context, timeout, process_result=_process_result,
            environment_factory=subprocess_environment, redact=self.api_key,
        )

    def __init__(self, model: str | None = None, *, api_key: str | None = None,
                 base_url: str | None = None, json_mode: bool | None = None):
        selected_key = api_key if api_key is not None else os.environ.get("AGENTKIT_API_KEY", "")
        selected_url = base_url if base_url is not None else os.environ.get("AGENTKIT_API_BASE_URL", "")
        selected_model = model if model is not None else os.environ.get("AGENTKIT_API_MODEL", "")
        if not all(isinstance(value, str) and value.strip()
                   for value in (selected_key, selected_url, selected_model)):
            raise ContractError("API provider requires an explicit key, HTTPS base URL and model.")
        if (not selected_key.isascii() or len(selected_key) > 512
                or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in selected_key)):
            raise ContractError("API key must be 1–512 ASCII characters without whitespace or controls.")
        if len(selected_model) > 200 or any(ord(char) < 32 or ord(char) == 127 for char in selected_model):
            raise ContractError("API model is invalid.")
        mode = os.environ.get("AGENTKIT_API_JSON_MODE", "on")
        if json_mode is None and mode not in {"on", "off"}:
            raise ContractError("AGENTKIT_API_JSON_MODE must be on or off.")
        self.json_mode = mode == "on" if json_mode is None else json_mode
        if not isinstance(self.json_mode, bool):
            raise ContractError("API JSON mode must be a boolean.")
        super().__init__(selected_model.strip(), api_key=selected_key, base_url=selected_url)
        # The engine binds checkpoints and approvals to this identity. Changing
        # endpoints must not resume another provider's pending execution.
        endpoint_digest = hashlib.sha256(self.base_url.encode("utf-8")).hexdigest()[:24]
        self.name = f"api:{endpoint_digest}"

    def _adapt_payload(self, payload: dict) -> dict:
        # OpenAI's current models reject max_tokens and a fixed temperature.
        if urlparse(self.base_url).hostname != OPENAI_HOST:
            return payload
        adapted = {key: value for key, value in payload.items() if key not in {"max_tokens", "temperature"}}
        if "max_tokens" in payload:
            adapted["max_completion_tokens"] = max(payload["max_tokens"], OPENAI_MIN_COMPLETION_TOKENS)
        if "tools" in payload:
            adapted["tools"] = [_openai_tool(tool) for tool in payload["tools"]]
        return adapted

    def _chat(self, messages: list[dict], timeout: float, *, tools: list[dict] | None = None) -> dict:
        try:
            return super()._chat(messages, timeout, tools=tools)
        except (RuntimeError, ContractError) as exc:
            raise type(exc)(str(exc).replace("DeepSeek", "Configured provider")) from exc
