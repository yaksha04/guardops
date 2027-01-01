package guardops.authz

import rego.v1

# Fail closed. A request matches an allow rule only when every required field
# is present and safe. A missing field makes the comparison undefined, the
# allow rule does not fire, and `default allow` stays false.
default allow := false

tier1 := {
	"get_failed_logs",
	"get_recent_commits",
	"read_workflow_yaml",
	"search_open_issues",
	"search_incidents",
	"read_repo_file",
}

write_actions := {
	"create_issue_comment",
	"create_draft_pr",
	"post_triage_summary",
}

comment_actions := {
	"create_issue_comment",
	"post_triage_summary",
}

default is_known := false

is_known if {
	input.action in tier1
}

is_known if {
	input.action in write_actions
}

# Workspace visual policy rules (optional input.workspace_policy).
# When omitted, these violations are false and baseline fail-closed gates apply.
workspace_protected_branch_hit if {
	some b in input.workspace_policy.protected_branches
	input.target_branch == b
}

workspace_protected_path_hit if {
	some p in input.workspace_policy.protected_paths
	some f in input.files_changed
	f == p
}

workspace_protected_path_hit if {
	some p in input.workspace_policy.protected_paths
	some f in input.files_changed
	startswith(f, p)
}

workspace_low_confidence_hit if {
	is_number(input.workspace_policy.min_confidence)
	input.confidence < input.workspace_policy.min_confidence
}

workspace_policy_ok if {
	not workspace_protected_branch_hit
	not workspace_protected_path_hit
	not workspace_low_confidence_hit
}

# Cost/budget, circuit breaker, and flaky suppression guardrails (optional input.guardrails).
# When omitted, these violations are false and baseline fail-closed gates apply.
guardrail_budget_exceeded if {
	input.guardrails.budget_exceeded == true
}

guardrail_circuit_breaker_open if {
	input.guardrails.circuit_breaker_open == true
}

guardrail_flaky_suppressed if {
	input.guardrails.flaky_suppressed == true
}

guardrails_ok if {
	not guardrail_budget_exceeded
	not guardrail_circuit_breaker_open
}

# Shared Tier 2 gates. `== false` and `== true` reject missing values.
tier2_gates if {
	input.human_approved == true
	input.critic_verified == true
	input.confidence >= 0.70
	input.injection_detected == false
	input.touches_protected_branch == false
	workspace_policy_ok
	guardrails_ok
}

allow if {
	input.action in tier1
	input.injection_detected == false
}

allow if {
	input.action in comment_actions
	tier2_gates
}

require_sandbox_pass if {
	not (input.workspace_policy.require_sandbox_pass == false)
}

sandbox_requirement_met if {
	input.sandbox_passed == true
}

sandbox_requirement_met if {
	not require_sandbox_pass
}

allow if {
	input.action == "create_draft_pr"
	tier2_gates
	sandbox_requirement_met
	not guardrail_flaky_suppressed
}

reasons contains "tier1_read" if {
	allow
	input.action in tier1
}

reasons contains "tier2_comment" if {
	allow
	input.action in comment_actions
}

reasons contains "tier2_draft_pr_sandbox" if {
	allow
	input.action == "create_draft_pr"
}

reasons contains "injection_detected" if {
	not allow
	input.injection_detected == true
}

reasons contains "unknown_action" if {
	not allow
	not is_known
}

reasons contains "human_approval_required" if {
	not allow
	input.action in write_actions
	not (input.human_approved == true)
}

reasons contains "critic_not_verified" if {
	not allow
	input.action in write_actions
	not (input.critic_verified == true)
}

reasons contains "low_confidence" if {
	not allow
	input.action in write_actions
	not (input.confidence >= 0.70)
}

reasons contains "protected_branch" if {
	not allow
	input.touches_protected_branch == true
}

reasons contains "workspace_protected_branch" if {
	not allow
	input.action in write_actions
	workspace_protected_branch_hit
}

reasons contains "workspace_protected_path" if {
	not allow
	input.action in write_actions
	workspace_protected_path_hit
}

reasons contains "workspace_low_confidence" if {
	not allow
	input.action in write_actions
	workspace_low_confidence_hit
}

reasons contains "budget_exceeded" if {
	not allow
	input.action in write_actions
	guardrail_budget_exceeded
}

reasons contains "circuit_breaker_open" if {
	not allow
	input.action in write_actions
	guardrail_circuit_breaker_open
}

reasons contains "flaky_suppressed" if {
	not allow
	input.action == "create_draft_pr"
	guardrail_flaky_suppressed
}

reasons contains "sandbox_required" if {
	not allow
	input.action == "create_draft_pr"
	require_sandbox_pass
	not (input.sandbox_passed == true)
}

reasons contains "default_deny" if {
	not allow
}

reason_list := [item | some item in reasons]

result := {
	"allow": allow,
	"reasons": reason_list,
}
