# 采购申请数量变更的业务策略门禁。
# 输入：变更单、目标采购申请、合同/预算快照、服务端解析的 actor 角色、
# 评估日期和重复提交标记。输入由应用解析，模型不提供策略事实。
# 结果：allow（自动路径）、need_approval（人工门禁）或 deny（禁止写回）。
package agentos.procurement

import rego.v1

# 默认拒绝：任何没有明确到达 allow 或 need_approval 的输入都会被拒绝，
# 不会被静默当成允许。
default decision := {
	"outcome": "deny",
	"reasons": ["default_deny"],
	"requested_amount": 0,
	"policy_version": "f3-1",
}

requested_amount := input.change.new_quantity * input.contract.unit_price

has_allowed_role if {
	some role in input.actor_roles
	role in {"procurement_user", "procurement_manager"}
}

deny_reasons contains "role_not_allowed" if {
	not has_allowed_role
}

deny_reasons contains "duplicate_submission" if {
	input.duplicate_submission == true
}

deny_reasons contains "contract_conflict" if {
	input.contract.material_id != input.change.material_id
}

deny_reasons contains "contract_conflict" if {
	input.contract.status != "active"
}

deny_reasons contains "contract_conflict" if {
	input.contract.valid_until < input.as_of
}

deny_reasons contains "purchase_request_conflict" if {
	input.purchase_request.material_id != input.change.material_id
}

deny_reasons contains "purchase_request_conflict" if {
	input.purchase_request.status != "open"
}

deny_reasons contains "version_conflict" if {
	input.change.expected_version != input.purchase_request.version
}

deny_reasons contains "budget_conflict" if {
	requested_amount > input.budget.remaining_budget
}

decision := {
	"outcome": "deny",
	"reasons": sort(deny_reasons),
	"requested_amount": requested_amount,
	"policy_version": "f3-1",
} if {
	count(deny_reasons) > 0
}

decision := {
	"outcome": "allow",
	"reasons": [],
	"requested_amount": requested_amount,
	"policy_version": "f3-1",
} if {
	count(deny_reasons) == 0
	requested_amount <= input.budget.threshold
}

decision := {
	"outcome": "need_approval",
	"reasons": ["amount_above_threshold"],
	"requested_amount": requested_amount,
	"policy_version": "f3-1",
} if {
	count(deny_reasons) == 0
	requested_amount > input.budget.threshold
}
