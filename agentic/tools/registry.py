"""
Central Tool Registry for the SiteSense agent.

Registers callable Python tools and generates OpenAI-compatible
function schemas for the agent reasoning loop.

Every tool is wrapped with the trusted-context authorization check from
``agentic.security``. This means authorization is enforced both when the agent
calls ``registry.execute`` and when application code/tests call a tool function
directly. Caller identity is never read from tool arguments.
"""

import functools
from typing import Dict, Any, Callable, List

from agentic.security import authorization_error


class ToolRegistry:
    """Stores tool implementations and their JSON function schemas."""

    def __init__(self):
        self._tools: Dict[str, Callable] = {}
        self._schemas: Dict[str, Dict[str, Any]] = {}

    def register(self, name: str, description: str, parameters: Dict[str, Any]):
        """Decorator to register a tool along with its parameter schema."""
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
                }
            }
            return guarded
        return decorator

    def get_tool(self, name: str) -> Callable:
        return self._tools.get(name)

    def get_all_schemas(self) -> List[Dict[str, Any]]:
        """Returns list of function schemas formatted for LLM tool calling."""
        return list(self._schemas.values())

    def list_tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def execute(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Executes a registered tool with authorization and error handling."""
        func = self._tools.get(name)
        if not func:
            return {
                "success": False,
                "error": f"Tool '{name}' is not registered in ToolRegistry."
            }

        # Defense in depth: check before invoking the guarded implementation.
        denial = authorization_error(name)
        if denial:
            return denial

        try:
            res = func(**args)
            # A tool implementation may deny internally (for example the SQL
            # branch of ``commentary``). Preserve that denial shape instead of
            # wrapping it as a successful result.
            if isinstance(res, dict) and res.get("authorization_denied"):
                return res
            return {"success": True, "result": res}
        except Exception as err:
            return {"success": False, "error": f"Error executing tool '{name}': {str(err)}"}


# Global registry singleton
registry = ToolRegistry()
