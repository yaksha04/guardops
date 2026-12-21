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

# Shared Tier 2 gates. `== false` and `== true` reject missing values.
tier2_gates if {
	input.human_approved == true
	input.critic_verified == true
	input.confidence >= 0.70
	input.injection_detected == false
	input.touches_protected_branch == false
}

allow if {
	input.action in tier1
	input.injection_detected == false
}

allow if {
	input.action in comment_actions
	tier2_gates
}

allow if {
	input.action == "create_draft_pr"
	tier2_gates
	input.sandbox_passed == true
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

reasons contains "sandbox_required" if {
	not allow
	input.action == "create_draft_pr"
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
