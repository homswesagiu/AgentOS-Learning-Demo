"""模型网关：测试用确定性替身和 OpenAI 兼容网关。"""

from __future__ import annotations

import json
from contextlib import nullcontext
from typing import Any

from agentos.errors import ConfigurationError, ModelInvocationError
from agentos.ports import ModelRequest, ModelResponse, TraceSink


class FakeModel:
    """确定性模型测试替身。

    它使用请求元数据中的标识返回符合 SuggestionDraft 形状的固定内容；
    测试可注入任意内容来覆盖非法模型输出路径。
    """

    def __init__(self, content: str | None = None) -> None:
        """初始化确定性模型替身。"""
        self._content = content
        self.calls: list[ModelRequest] = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        """返回固定建议，不访问网络。"""
        self.calls.append(request)
        content = self._content if self._content is not None else self._default_content(request)
        return ModelResponse(content=content, model="fake-model", usage=None)

    @staticmethod
    def _default_content(request: ModelRequest) -> str:
        """构造符合契约的默认 JSON 建议。"""
        exception_id = str(request.metadata.get("exception_id", "UNKNOWN"))
        material_id = str(request.metadata.get("material_id", "UNKNOWN"))
        raw_warnings = request.metadata.get("warnings", [])
        warnings = [str(item) for item in raw_warnings] if isinstance(raw_warnings, list) else []
        raw_evidence_ids = request.metadata.get("evidence_ids", [])
        evidence_ids = (
            [str(item) for item in raw_evidence_ids]
            if isinstance(raw_evidence_ids, list)
            else []
        )
        return json.dumps(
            {
                "exception_id": exception_id,
                "material_id": material_id,
                "recommendation": "暂缓本次采购，核对合同价并补充比价后再提交。",
                "rationale": "FakeModel 的确定性建议，仅用于验证契约和链路，不代表真实模型判断。",
                "risk_flags": ["fake_model"],
                "data_quality_warnings": warnings,
                "evidence_ids": evidence_ids,
            },
            ensure_ascii=False,
        )


class HigressModelGateway:
    """指向 Higress 的 OpenAI 兼容客户端。

    应用只持有 Higress 地址和网关凭证；上游 provider 凭证与模型映射
    都隐藏在 Higress 之后。
    """

    def __init__(
        self,
        *,
        client: Any | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
        temperature: float = 1.0,
        allowed_models: set[str] | None = None,
        trace_sink: TraceSink | None = None,
        max_output_tokens: int | None = None,
        max_retries: int = 0,
    ) -> None:
        """初始化 OpenAI 兼容网关客户端。"""
        if client is None:
            if not base_url:
                raise ConfigurationError("HIGRESS_BASE_URL is required")
            if not api_key:
                raise ConfigurationError("HIGRESS_API_KEY is required")
            from openai import OpenAI

            client = OpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=timeout_seconds,
                max_retries=max_retries,
            )
        self._client = client
        self._temperature = temperature
        self._allowed_models = set(allowed_models) if allowed_models is not None else None
        self._trace_sink = trace_sink
        self._max_output_tokens = max_output_tokens

    def complete(self, request: ModelRequest) -> ModelResponse:
        """通过网关调用模型。"""
        context = (
            self._trace_sink.span(
                "gateway.request",
                {
                    "gateway.kind": "higress",
                    "model.alias": request.model_alias,
                    "langfuse.observation.type": "chain",
                },
            )
            if self._trace_sink is not None
            else nullcontext(None)
        )
        with context as span:
            return self._complete(span, request)

    def _complete(self, span: Any, request: ModelRequest) -> ModelResponse:
        """发送请求、处理响应并写入 OTel 属性。"""
        extra_headers: dict[str, str] = {}
        trace_id = request.metadata.get("trace_id")
        task_id = request.metadata.get("task_id")
        if isinstance(trace_id, str) and trace_id:
            extra_headers["x-request-id"] = trace_id
            extra_headers["x-agentos-trace-id"] = trace_id
        if isinstance(task_id, str) and task_id:
            extra_headers["x-agentos-task-id"] = task_id
        kwargs: dict[str, Any] = {
            "model": request.model_alias,
            "messages": [message.model_dump() for message in request.messages],
            "temperature": self._temperature,
        }
        if extra_headers:
            kwargs["extra_headers"] = extra_headers
        if self._max_output_tokens is not None:
            kwargs["max_tokens"] = self._max_output_tokens
        try:
            response = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            if span is not None:
                span.set_attribute("langfuse.observation.level", "ERROR")
                span.set_attribute(
                    "langfuse.observation.status_message",
                    f"{type(exc).__name__}",
                )
            raise ModelInvocationError(
                f"模型网关调用失败（{type(exc).__name__}）",
                details=self._invocation_error_details(exc),
            ) from exc

        try:
            message = response.choices[0].message
            content = message.content or ""
            reasoning = getattr(message, "reasoning_content", None)
        except (AttributeError, IndexError) as exc:
            if span is not None:
                span.set_attribute("langfuse.observation.level", "ERROR")
            raise ModelInvocationError("模型网关返回格式不合法") from exc

        if not content.strip():
            raise ModelInvocationError("模型网关返回空内容")
        if not isinstance(reasoning, str) or not reasoning.strip():
            reasoning = None

        usage: dict[str, Any] | None = None
        raw_usage = getattr(response, "usage", None)
        if raw_usage is not None:
            if hasattr(raw_usage, "model_dump"):
                usage = raw_usage.model_dump()
            elif isinstance(raw_usage, dict):
                usage = dict(raw_usage)

        actual_model = getattr(response, "model", None)
        if self._allowed_models is not None:
            if not actual_model:
                raise ModelInvocationError("模型网关响应缺少实际模型标识")
            if actual_model not in self._allowed_models:
                raise ModelInvocationError(
                    "模型网关返回了未配置的模型",
                    details=[{"model": actual_model}],
                )

        if span is not None:
            if actual_model:
                span.set_attribute("model.actual", actual_model)
            if usage:
                total = usage.get("total_tokens")
                if isinstance(total, (int, float)):
                    span.set_attribute("model.total_tokens", total)
        return ModelResponse(
            content=content,
            model=actual_model,
            usage=usage,
            reasoning=reasoning,
        )

    @staticmethod
    def _invocation_error_details(exc: Exception) -> list[dict[str, Any]]:
        """提取网关调用异常详情。"""
        details: dict[str, Any] = {
            "error_type": type(exc).__name__,
            "message": str(exc)[:500],
        }
        status_code = getattr(exc, "status_code", None)
        if status_code is not None:
            details["status_code"] = status_code
        response = getattr(exc, "response", None)
        body = getattr(exc, "body", None)
        if body is None and response is not None:
            body = getattr(response, "text", None)
        if body is not None:
            if isinstance(body, str):
                text = body
            else:
                try:
                    text = json.dumps(body, ensure_ascii=False)
                except (TypeError, ValueError):
                    text = str(body)
            details["provider_error"] = text[:2000]
        return [details]
