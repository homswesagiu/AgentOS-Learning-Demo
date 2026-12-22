"""应用配置；provider key 不在此处，只保存网关凭证。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from agentos.errors import ConfigurationError


class Settings(BaseSettings):
    """应用配置；provider key 不在此处，只保存网关凭证。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    model_backend: Literal["fake", "higress"] = "fake"
    model_alias: str = Field(default="procurement-analysis", min_length=1)
    model_profiles_path: Path = Path("data/fake/model_profiles.json")
    model_min_context_tokens: int = Field(default=32000, gt=0)
    model_fallback_required: bool = True
    graph_max_steps: int = Field(default=12, ge=1)
    model_max_total_tokens: int = Field(default=20000, gt=0)
    model_max_output_tokens: int = Field(default=2048, gt=0)
    model_max_retries: int = Field(default=0, ge=0)

    higress_base_url: str | None = None
    higress_api_key: SecretStr | None = None
    higress_timeout_seconds: float = Field(default=30.0, gt=0)

    agentos_db_path: Path = Path("var/agentos.sqlite3")
    agentos_data_dir: Path = Path("data/fake")
    tool_backend: Literal["local", "mcp"] = "local"
    mcp_server_url: str = "http://127.0.0.1:8090/agentos-tools/sse"
    mcp_timeout_seconds: float = Field(default=20.0, gt=0)
    agentos_evidence_path: Path = Path("data/fake/knowledge_documents.json")
    evidence_top_k: int = Field(default=3, gt=0)
    evidence_min_similarity: float = Field(default=0.1, ge=-1.0, le=1.0)
    otel_console_export: bool = False
    otel_otlp_export: bool = False
    otel_service_name: str = Field(default="agentos-demo", min_length=1)
    otel_environment: str = Field(default="development", min_length=1)
    otel_exporter_otlp_endpoint: str | None = None
    otel_exporter_otlp_traces_endpoint: str | None = None
    otel_exporter_otlp_headers: SecretStr | None = None
    otel_metrics_console_export: bool = False
    otel_capture_content: bool = True
    langfuse_host: str | None = None
    langfuse_base_url: str | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_project_id: str | None = None

    agentos_users_path: Path = Path("data/fake/users.json")
    fake_erp_db_path: Path = Path("var/fake_erp.sqlite3")
    fake_erp_requests_path: Path = Path("data/fake/purchase_requests.json")
    policy_dir: Path = Path("policies")
    opa_path: str | None = None
    opa_timeout_seconds: float = Field(default=15.0, gt=0)
    approval_timeout_seconds: float = Field(default=86400.0, gt=0)
    outbox_max_attempts: int = Field(default=3, ge=1)
    outbox_backoff_seconds: float = Field(default=30.0, ge=0)
    outbox_lease_seconds: float = Field(default=60.0, gt=0)
    outbox_batch_size: int = Field(default=10, gt=0)

    def langfuse_base(self) -> str | None:
        """返回 Langfuse 基础 URL。"""
        raw = (self.langfuse_base_url or self.langfuse_host or "").strip()
        return raw.rstrip("/") or None

    def langfuse_project(self) -> str | None:
        """返回 Langfuse 项目 ID。"""
        if self.langfuse_project_id and self.langfuse_project_id.strip():
            return self.langfuse_project_id.strip()
        # 当前 Langfuse 文档使用项目 ID 作为 LANGFUSE_PUBLIC_KEY；
        # 旧式项目 API key 以 pk-lf- 开头，不是项目 ID。
        if self.langfuse_public_key is not None:
            value = self.langfuse_public_key.get_secret_value().strip()
            if value and not value.startswith("pk-lf-"):
                return value
        return None

    def effective_otel_otlp_export(self) -> bool:
        """判断是否启用 OTLP trace 导出。"""
        if self.otel_otlp_export:
            return True
        return bool(
            self.langfuse_base()
            and self.langfuse_secret_key is not None
            and self.langfuse_project()
        )

    def otlp_traces_endpoint(self) -> str | None:
        """生成 OTLP traces 完整端点。"""
        raw = (
            self.otel_exporter_otlp_traces_endpoint
            or self.otel_exporter_otlp_endpoint
            or ""
        ).strip()
        if not raw:
            base = self.langfuse_base()
            if not base:
                return None
            raw = f"{base}/api/public/otel"
        if raw.rstrip("/").endswith("/v1/traces"):
            return raw
        return raw.rstrip("/") + "/v1/traces"

    def otlp_headers(self) -> dict[str, str]:
        """生成 OTLP 请求头。"""
        if self.otel_exporter_otlp_headers is not None:
            raw = self.otel_exporter_otlp_headers.get_secret_value().strip()
            if not raw:
                return {}
            headers: dict[str, str] = {}
            for item in raw.split(","):
                if "=" not in item:
                    continue
                key, value = item.split("=", 1)
                if key.strip():
                    headers[key.strip()] = value.strip()
            return headers
        project = self.langfuse_project()
        if self.langfuse_secret_key is not None and project:
            return {
                "Authorization": "Bearer "
                + self.langfuse_secret_key.get_secret_value().strip(),
                "langfuse-project-id": project,
                "x-langfuse-ingestion-version": "4",
            }
        return {}

    def require_higress(self) -> tuple[str, str]:
        """要求 Higress 配置存在，否则抛出配置错误。"""
        base_url = (self.higress_base_url or "").strip()
        api_key = (
            self.higress_api_key.get_secret_value().strip()
            if self.higress_api_key is not None
            else ""
        )
        if not base_url:
            raise ConfigurationError("MODEL_BACKEND=higress requires HIGRESS_BASE_URL")
        if not api_key:
            raise ConfigurationError("MODEL_BACKEND=higress requires HIGRESS_API_KEY")
        return base_url, api_key
