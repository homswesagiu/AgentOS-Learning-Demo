"""受治理采购申请变更的策略和审批状态图。

图可以中断等待人工审批，并在稍后恢复；它不直接写 ERP，审批通过的变更
会交给 Outbox 处理器。
"""

from __future__ import annotations

from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from agentos.domain.contracts import (
    ErrorInfo,
    PurchaseRequestChange,
)
from agentos.errors import AgentOSError
from agentos.ports import (
    ErpGateway,
    PolicyDecisionPoint,
    ProcurementToolGateway,
    TraceSink,
)


class ChangeState(TypedDict, total=False):
    """变更与审批状态图的状态结构。"""
    task_id: str
    trace_id: str
    change: dict[str, Any]
    actor_roles: list[str]
    duplicate_submission: bool
    as_of: str
    policy_decision: dict[str, Any]
    approval_decision: dict[str, Any]
    status: str
    errors: list[dict[str, Any]]


def _error(code: str, message: str, details: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """构造错误信息字典。"""
    return ErrorInfo(code=code, message=message, details=details or []).model_dump(
        mode="json"
    )


def build_change_graph(
    *,
    policy_engine: PolicyDecisionPoint,
    erp: ErpGateway,
    tools: ProcurementToolGateway,
    trace_sink: TraceSink,
    checkpointer: Any,
) -> Any:
    """构建策略和人工审批状态图。"""

    def evaluate_policy(state: ChangeState) -> dict[str, Any]:
        """评估变更策略。"""
        change_id = ""
        try:
            change = PurchaseRequestChange.model_validate(state.get("change", {}))
            change_id = change.change_id
            purchase_request = erp.get_purchase_request(
                change.patch.purchase_request_id
            )
            contract = tools.contract(change.material_id)
            budget = tools.budget(change.material_id)
            policy_input = {
                "change": {
                    "purchase_request_id": change.patch.purchase_request_id,
                    "material_id": change.material_id,
                    "new_quantity": change.patch.new_quantity,
                    "expected_version": change.patch.expected_version,
                },
                "purchase_request": purchase_request.model_dump(mode="json"),
                "contract": contract.model_dump(mode="json"),
                "budget": budget.model_dump(mode="json"),
                "actor_roles": list(state.get("actor_roles") or []),
                "as_of": state.get("as_of") or date.today().isoformat(),
                "duplicate_submission": bool(
                    state.get("duplicate_submission", False)
                ),
            }
            with trace_sink.span(
                "policy.evaluate",
                {
                    "change_id": change_id,
                    "duplicate_submission": bool(
                        state.get("duplicate_submission", False)
                    ),
                    "langfuse.observation.type": "guardrail",
                },
            ):
                decision = policy_engine.evaluate(policy_input)
            workflow_status = {
                "allow": "allowed",
                "deny": "denied",
                "need_approval": "need_approval",
            }[decision.outcome]
            return {
                "policy_decision": decision.model_dump(mode="json"),
                "status": workflow_status,
            }
        except ValidationError as exc:
            return {
                "status": "failed",
                "errors": [
                    _error(
                        "INVALID_STATE",
                        "变更工作流状态不合法",
                        [
                            {
                                "loc": ".".join(str(part) for part in item.get("loc", ())),
                                "type": item.get("type", ""),
                                "msg": item.get("msg", ""),
                            }
                            for item in exc.errors(
                                include_url=False,
                                include_context=False,
                                include_input=False,
                            )
                        ],
                    )
                ],
            }
        except AgentOSError as exc:
            return {
                "status": "failed",
                "errors": [_error(exc.code, exc.message, exc.details)],
            }

    def request_approval(state: ChangeState) -> dict[str, Any]:
        """请求人工审批并等待恢复。"""
        decision = interrupt(
            {
                "change_id": state.get("change", {}).get("change_id"),
                "task_id": state.get("task_id"),
                "policy": state.get("policy_decision"),
            }
        )
        if isinstance(decision, dict):
            return {"approval_decision": decision}
        return {"approval_decision": {"decision": str(decision)}}

    def route_after_policy(state: ChangeState) -> str:
        """策略评估后的路由。"""
        if state.get("status") == "need_approval":
            return "request_approval"
        return "end"

    builder = StateGraph(ChangeState)
    builder.add_node("evaluate_policy", evaluate_policy)
    builder.add_node("request_approval", request_approval)
    builder.add_edge(START, "evaluate_policy")
    builder.add_conditional_edges(
        "evaluate_policy",
        route_after_policy,
        {"request_approval": "request_approval", "end": END},
    )
    builder.add_edge("request_approval", END)
    return builder.compile(checkpointer=checkpointer)
