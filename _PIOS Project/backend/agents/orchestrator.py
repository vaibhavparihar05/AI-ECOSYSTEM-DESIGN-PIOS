from typing import Any, Dict, Optional


class OrchestratorAgent:
    """Minimal v1 orchestrator placeholder.

    In later iterations, this will be implemented with LangGraph to route
    between Career/Learning/Research agents.
    """

    def run(self, user_id: int, intent: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = payload or {}
        return {
            "intent": intent,
            "user_id": user_id,
            "result": f"Orchestrator received intent '{intent}' (v1 stub).",
            "payload": payload,
        }

