"""
Public Facade Service for Gemini Autonomous Quant Research & Paper Trading Agent.
"""

from typing import Any, Dict, List, Optional

from backend.agent_controller.agent import AutonomousQuantAgent
from backend.agent_controller.config import AgentControllerConfig
from backend.agent_controller.gemini_client import GeminiClient
from backend.agent_controller.memory import AgentMemoryRepository
from backend.agent_controller.safety import AgentSafetyGuard
from backend.agent_controller.schemas import (
    AgentRunRequest,
    AgentRunResult,
    AgentSessionDetail,
    AgentSessionSummary,
    GeminiHealthStatus,
    ToolSpec,
)
from backend.paper_trading.broker.mock_broker import MockBroker


class AgentService:
    """Clean high-level entry point for FastAPI routes, CLI tasks, demos, and tests."""

    def __init__(
        self,
        config: Optional[AgentControllerConfig] = None,
        gemini_client: Optional[GeminiClient] = None,
        broker: Optional[MockBroker] = None,
        memory_repo: Optional[AgentMemoryRepository] = None,
    ):
        self.config = config or AgentControllerConfig.from_env()
        self.gemini_client = gemini_client or GeminiClient()
        self.broker = broker or MockBroker()
        self.memory_repo = memory_repo or AgentMemoryRepository()
        self.agent = AutonomousQuantAgent(
            config=self.config,
            gemini_client=self.gemini_client,
            broker=self.broker,
            memory_repo=self.memory_repo,
        )
        self.safety_guard = AgentSafetyGuard(config=self.config, broker=self.broker)
        # Mark any sessions that are stuck in RUNNING state from interrupted processes
        self.memory_repo.mark_stale_running_sessions_failed(older_than_hours=2)

    def get_gemini_status(self, validate_live: bool = False) -> GeminiHealthStatus:
        return self.gemini_client.probe_status(validate_live=validate_live)

    def list_tools(self) -> List[ToolSpec]:
        return self.agent.registry.list_specs()

    def run_objective(self, request: AgentRunRequest) -> AgentRunResult:
        return self.agent.run(request)

    def list_sessions(
        self, limit: int = 20, paper_account_id: Optional[str] = None
    ) -> List[AgentSessionSummary]:
        return self.memory_repo.list_sessions(limit=limit, paper_account_id=paper_account_id)

    def get_session(self, session_id: str) -> Optional[AgentSessionDetail]:
        return self.memory_repo.get_session_detail(session_id)

    def get_paper_account_overview(self, paper_account_id: str) -> Optional[Dict[str, Any]]:
        acc = self.safety_guard.resolve_paper_account(paper_account_id, allow_create_isolated=False)
        if acc is None:
            return None
        return self.agent.registry._tool_paper_account_state(
            type("_A", (), {"paper_account_id": paper_account_id, "allow_create_isolated": False})()
        )

    def trigger_kill_switch(self, paper_account_id: str, reason: str = "UI_EMERGENCY_STOP") -> Dict[str, Any]:
        acc = self.safety_guard.trigger_kill_switch(paper_account_id, reason=reason)
        return {
            "account_id": acc.account_id,
            "account_name": acc.account_name,
            "kill_switch_state": acc.kill_switch_state.value,
            "kill_switch_reason": acc.kill_switch_reason,
            "updated_at": acc.kill_switch_updated_at,
        }

    def reset_kill_switch(self, paper_account_id: str, operator_note: str = "UI_OPERATOR_RESET") -> Dict[str, Any]:
        acc = self.safety_guard.reset_kill_switch(paper_account_id, operator_note=operator_note)
        return {
            "account_id": acc.account_id,
            "account_name": acc.account_name,
            "kill_switch_state": acc.kill_switch_state.value,
            "kill_switch_reason": acc.kill_switch_reason,
            "updated_at": acc.kill_switch_updated_at,
        }

