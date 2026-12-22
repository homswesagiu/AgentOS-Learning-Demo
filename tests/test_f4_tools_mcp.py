from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from agentos.adapters.mcp_tools import McpProcurementToolGateway
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.api.tool_service import create_tool_app
from agentos.errors import ToolDataInvalidError, ToolUnavailableError
from tests.base import DATA_DIR, workspace_tempdir


class ToolServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        app = create_tool_app(
            JSONFileProcurementTools(DATA_DIR),
            public_base_url="http://host.docker.internal:9000",
        )
        self.client = TestClient(app)
        self.spec = self.client.get("/openapi.json").json()

    def test_tool_endpoints_return_contract_shapes(self) -> None:
        inventory = self.client.get(
            "/tools/inventory", params={"material_id": "MOTOR-42"}
        )
        self.assertEqual(200, inventory.status_code)
        self.assertEqual(40, inventory.json()["available_qty"])

        contract = self.client.get(
            "/tools/contract", params={"material_id": "MOTOR-42"}
        )
        self.assertEqual(200, contract.status_code)
        self.assertEqual("恒远装备", contract.json()["supplier"])

        budget = self.client.get(
            "/tools/budget", params={"material_id": "MOTOR-42"}
        )
        self.assertEqual(200, budget.status_code)
        self.assertEqual(150000.0, budget.json()["remaining_budget"])

    def test_missing_material_returns_explicit_error(self) -> None:
        response = self.client.get(
            "/tools/inventory", params={"material_id": "NO-SUCH-MATERIAL"}
        )
        self.assertEqual(404, response.status_code)
        self.assertEqual("TOOL_DATA_MISSING", response.json()["error"]["code"])

    def test_tool_data_file_failure_is_not_exposed_as_success(self) -> None:
        with workspace_tempdir() as tmp:
            app = create_tool_app(JSONFileProcurementTools(Path(tmp)))
            client = TestClient(app)
            response = client.get(
                "/tools/inventory", params={"material_id": "MOTOR-42"}
            )
        self.assertEqual(503, response.status_code)
        self.assertEqual("TOOL_UNAVAILABLE", response.json()["error"]["code"])

    def test_openapi_is_3_0_and_exposes_only_read_tools(self) -> None:
        self.assertEqual("3.0.3", self.spec["openapi"])
        self.assertEqual(
            {"/tools/inventory", "/tools/contract", "/tools/budget"},
            set(self.spec["paths"]),
        )
        operations = {
            operation["operationId"]
            for path in self.spec["paths"].values()
            for operation in path.values()
        }
        self.assertEqual({"inventory", "contract", "budget"}, operations)
        self.assertEqual(
            [{"url": "http://host.docker.internal:9000"}],
            self.spec.get("servers", []),
        )

    def test_health_is_available_but_not_in_openapi(self) -> None:
        self.assertEqual(200, self.client.get("/health").status_code)
        self.assertNotIn("/health", self.spec["paths"])


class McpToolResultParsingTests(unittest.TestCase):
    def test_unreachable_mcp_server_is_explicit(self) -> None:
        gateway = McpProcurementToolGateway(
            "http://127.0.0.1:1/agentos-tools/sse",
            timeout_seconds=0.5,
        )
        with self.assertRaises(ToolUnavailableError):
            gateway.list_tools()

    def test_parses_converter_response_template(self) -> None:
        text = (
            "# API Response Information\n\n"
            "## Original Response\n\n"
            '{"material_id":"MOTOR-42","available_qty":40}'
        )
        payload = McpProcurementToolGateway._parse_response(text, "inventory")
        self.assertEqual(40, payload["available_qty"])

    def test_parses_plain_json_and_code_fence(self) -> None:
        self.assertEqual(
            {"available_qty": 40},
            McpProcurementToolGateway._parse_response(
                '{"available_qty": 40}', "inventory"
            ),
        )
        self.assertEqual(
            {"available_qty": 40},
            McpProcurementToolGateway._parse_response(
                '```json\n{"available_qty": 40}\n```', "inventory"
            ),
        )

    def test_invalid_mcp_payload_is_explicit(self) -> None:
        with self.assertRaises(ToolDataInvalidError):
            McpProcurementToolGateway._parse_response("not json", "inventory")


if __name__ == "__main__":
    unittest.main()
