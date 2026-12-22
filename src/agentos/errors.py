"""统一的业务错误类型和错误码。"""

from __future__ import annotations

from typing import Any


class AgentOSError(Exception):
    """所有 AgentOS 业务错误的基类。"""
    code = "AGENTOS_ERROR"

    def __init__(
        self,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        """保存错误消息、错误码和结构化详情。"""
        super().__init__(message)
        self.message = message
        self.details = list(details or [])


class ConfigurationError(AgentOSError):
    """配置错误。"""
    code = "CONFIGURATION_ERROR"


class ToolError(AgentOSError):
    """工具错误基类。"""
    code = "TOOL_ERROR"


class ToolUnavailableError(ToolError):
    """工具不可用。"""
    code = "TOOL_UNAVAILABLE"


class ToolDataMissingError(ToolError):
    """工具数据缺失。"""
    code = "TOOL_DATA_MISSING"


class ToolDataInvalidError(ToolError):
    """工具数据非法。"""
    code = "TOOL_DATA_INVALID"


class ModelError(AgentOSError):
    """模型错误基类。"""
    code = "MODEL_ERROR"


class ModelInvocationError(ModelError):
    """模型调用失败。"""
    code = "MODEL_INVOCATION_FAILED"


class ModelOutputValidationError(ModelError):
    """模型输出校验失败。"""
    code = "MODEL_OUTPUT_INVALID"


class ModelCapabilityError(ModelError):
    """模型能力不满足要求。"""
    code = "MODEL_CAPABILITY_UNSUPPORTED"


class BudgetExceededError(AgentOSError):
    """任务预算超限。"""
    code = "BUDGET_EXCEEDED"


class EvidenceError(AgentOSError):
    """证据错误基类。"""
    code = "EVIDENCE_ERROR"


class EvidenceUnavailableError(EvidenceError):
    """证据服务不可用。"""
    code = "EVIDENCE_UNAVAILABLE"


class EvidenceDataInvalidError(EvidenceError):
    """证据数据非法。"""
    code = "EVIDENCE_DATA_INVALID"


class AuthorizationError(AgentOSError):
    """操作者无权执行该动作。"""
    code = "AUTHORIZATION_DENIED"


class PolicyEvaluationError(AgentOSError):
    """策略评估失败。"""
    code = "POLICY_EVALUATION_FAILED"


class ChangeNotFoundError(AgentOSError):
    """变更单不存在。"""
    code = "CHANGE_NOT_FOUND"


class ChangeStateError(AgentOSError):
    """变更状态不允许当前操作。"""
    code = "CHANGE_STATE_INVALID"


class PurchaseRequestNotFoundError(AgentOSError):
    """采购申请不存在。"""
    code = "PURCHASE_REQUEST_NOT_FOUND"


class OutboxError(AgentOSError):
    """Outbox 错误。"""
    code = "OUTBOX_ERROR"


class TaskNotFoundError(AgentOSError):
    """任务不存在。"""
    code = "TASK_NOT_FOUND"


class SuggestionUnavailableError(AgentOSError):
    """当前任务没有可用的模型建议。"""
    code = "SUGGESTION_UNAVAILABLE"
