from __future__ import annotations

import os
import unittest

from agentos.adapters.mcp_tools import McpProcurementToolGateway


@unittest.skipUnless(
    os.getenv("RUN_LIVE_MCP") == "1",
    "Live MCP test requires RUN_LIVE_MCP=1 and running tools/Higress services",
)
class LiveMcpToolTests(unittest.TestCase):
    def test_tools_list_and_tools_call(self) -> None:
        url = os.getenv("MCP_SERVER_URL", "http://localhost:8090/agentos-tools/sse")
        gateway = McpProcurementToolGateway(url, timeout_seconds=20)
        self.assertTrue(
            {"inventory", "contract", "budget"}.issubset(set(gateway.list_tools()))
        )
        inventory = gateway.inventory("MOTOR-42")
        self.assertEqual(40, inventory.available_qty)
        contract = gateway.contract("MOTOR-42")
        self.assertEqual("恒远装备", contract.supplier)
        budget = gateway.budget("MOTOR-42")
        self.assertEqual(150000.0, budget.remaining_budget)


if __name__ == "__main__":
    unittest.main()
