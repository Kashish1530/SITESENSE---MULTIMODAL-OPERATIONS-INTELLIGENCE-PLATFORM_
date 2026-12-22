"""
Central Tool Registry for the SiteSense agent.

Registers callable Python tools with typed JSON schemas, validates schemas at
registration time, and validates tool arguments before execution.
"""

import functools
import time
from typing import Dict, Any, Callable, List, Optional, Tuple
from jsonschema import Draft7Validator, ValidationError, validate as jsonschema_validate
from agentic.security import authorization_error
from agentic.tracing_bridge import log_flow_step


class ToolRegistry:
    """Stores tool implementations, typed JSON schemas, and performs argument validation."""

    def __init__(self):
        self._tools: Dict[str, Callable] = {}
        self._schemas: Dict[str, Dict[str, Any]] = {}

    def register(self, name: str, description: str, parameters: Dict[str, Any]):
        """Decorator to register a tool along with a validated OpenAI-compatible JSON schema."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Tool name must be a non-empty string.")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"Tool '{name}' must define a non-empty model description.")
        if not isinstance(parameters, dict) or parameters.get("type") != "object":
            raise ValueError(f"Tool '{name}' parameters schema must be a JSON object schema.")
        if not isinstance(parameters.get("properties"), dict):
            raise ValueError(f"Tool '{name}' parameters schema must define a 'properties' mapping.")
        Draft7Validator.check_schema(parameters)

        def decorator(func: Callable):
            @functools.wraps(func)
            def guarded(*args, **kwargs):
                denial = authorization_error(name)
                if denial:
                    return denial
                return func(*args, **kwargs)

            self._tools[name] = guarded
            self._schemas[name] = {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": parameters,
                },
            }
            return guarded

        return decorator

    def unregister(self, name: str) -> bool:
        """Removes a registered tool and its schema from the registry."""
        removed_tool = self._tools.pop(name, None)
        removed_schema = self._schemas.pop(name, None)
        return removed_tool is not None or removed_schema is not None

    def get_tool(self, name: str) -> Optional[Callable]:
        return self._tools.get(name)

    def get_schema(self, name: str) -> Optional[Dict[str, Any]]:
        return self._schemas.get(name)

    def get_all_schemas(self) -> List[Dict[str, Any]]:
        """Returns list of function schemas formatted for LLM tool calling."""
        return list(self._schemas.values())

    def list_tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def validate_args(self, name: str, args: Any) -> Tuple[bool, Dict[str, Any], Optional[str]]:
        """Validates incoming tool arguments against the tool's registered JSON schema."""
        schema_entry = self._schemas.get(name)
        if not schema_entry:
            return False, {}, f"Tool '{name}' is not registered in ToolRegistry."

        candidate = {} if args is None else args
        if not isinstance(candidate, dict):
            return (
                False,
                {},
                f"Invalid arguments for tool '{name}': expected object, got {type(candidate).__name__}.",
            )

        param_schema = schema_entry["function"]["parameters"]
        strict_schema = (
            param_schema
            if "additionalProperties" in param_schema
            else {**param_schema, "additionalProperties": False}
        )
        try:
            jsonschema_validate(instance=candidate, schema=strict_schema)
        except ValidationError as err:
            return False, {}, f"Argument validation failed for tool '{name}': {err.message}"

        return True, candidate, None

    def execute(self, name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Validates arguments against schema and executes a registered tool with error handling."""
        func = self._tools.get(name)
        if not func:
            return {
                "success": False,
                "error": f"Tool '{name}' is not registered in ToolRegistry.",
            }

        denial = authorization_error(name)
        if denial:
            log_flow_step("TOOL", "tool call denied", level="warning", tool=name)
            return denial

        is_valid, clean_args, validation_error = self.validate_args(name, args)
        if not is_valid:
            log_flow_step(
                "TOOL",
                "tool argument validation failed",
                level="warning",
                tool=name,
                error=validation_error,
            )
            return {"success": False, "error": validation_error}

        t0 = time.perf_counter()
        log_flow_step("TOOL", "executing agent tool", tool=name)
        try:
            res = func(**clean_args)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if isinstance(res, dict) and res.get("authorization_denied"):
                log_flow_step(
                    "TOOL",
                    "tool execution denied",
                    level="warning",
                    tool=name,
                    latency_ms=elapsed_ms,
                )
                return res
            log_flow_step(
                "TOOL",
                "tool execution completed",
                tool=name,
                latency_ms=elapsed_ms,
            )
            return {"success": True, "result": res}
        except Exception as err:
            return {"success": False, "error": f"Error executing tool '{name}': {str(err)}"}


# Global registry singleton
registry = ToolRegistry()
