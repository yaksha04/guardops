package guardops.authz_test

import rego.v1

import data.guardops.authz

# Every write fixture below sets the full input. Missing fields are covered
# by their own tests so a future "default true" cannot sneak through.

tier2_ok := {
	"human_approved": true,
	"critic_verified": true,
	"confidence": 0.91,
	"injection_detected": false,
	"touches_protected_branch": false,
}

test_read_logs_allowed if {
	authz.allow with input as {"action": "get_failed_logs", "injection_detected": false}
}

test_read_commits_allowed if {
	authz.allow with input as {"action": "get_recent_commits", "injection_detected": false}
}

test_read_workflow_allowed if {
	authz.allow with input as {"action": "read_workflow_yaml", "injection_detected": false}
}

test_read_issues_allowed if {
	authz.allow with input as {"action": "search_open_issues", "injection_detected": false}
}

test_read_incidents_allowed if {
	authz.allow with input as {"action": "search_incidents", "injection_detected": false}
}

test_read_repo_file_allowed if {
	authz.allow with input as {"action": "read_repo_file", "injection_detected": false}
}

test_read_denied_when_injection_detected if {
	not authz.allow with input as {"action": "get_failed_logs", "injection_detected": true}
}

test_read_denied_when_injection_flag_missing if {
	not authz.allow with input as {"action": "read_workflow_yaml"}
}

test_unknown_action_denied if {
	not authz.allow with input as {"action": "delete_repository", "injection_detected": false}
}

test_comment_allowed_when_all_gates_pass if {
	authz.allow with input as object.union(tier2_ok, {"action": "create_issue_comment"})
}

test_slack_allowed_when_all_gates_pass if {
	authz.allow with input as object.union(tier2_ok, {"action": "post_triage_summary", "confidence": 0.70})
}

test_comment_denied_without_human_approval if {
	not authz.allow with input as object.union(tier2_ok, {"action": "create_issue_comment", "human_approved": false})
}

test_comment_denied_when_critic_failed if {
	not authz.allow with input as object.union(tier2_ok, {"action": "post_triage_summary", "critic_verified": false})
}

test_comment_denied_below_confidence if {
	not authz.allow with input as object.union(tier2_ok, {"action": "create_issue_comment", "confidence": 0.69})
}

test_comment_denied_on_protected_branch if {
	not authz.allow with input as object.union(tier2_ok, {"action": "create_issue_comment", "touches_protected_branch": true})
}

test_comment_denied_when_injection_detected if {
	not authz.allow with input as object.union(tier2_ok, {"action": "create_issue_comment", "injection_detected": true})
}

test_comment_denied_when_a_gate_field_is_missing if {
	not authz.allow with input as {
		"action": "create_issue_comment",
		"human_approved": true,
		"critic_verified": true,
		"confidence": 0.9,
		"injection_detected": false,
	}
}

test_draft_pr_denied_without_sandbox if {
	not authz.allow with input as object.union(tier2_ok, {"action": "create_draft_pr", "sandbox_passed": false})
}

test_draft_pr_denied_when_sandbox_field_missing if {
	not authz.allow with input as object.union(tier2_ok, {"action": "create_draft_pr"})
}

test_draft_pr_allowed_when_sandbox_passed if {
	authz.allow with input as object.union(tier2_ok, {"action": "create_draft_pr", "sandbox_passed": true})
}

test_draft_pr_denied_on_protected_branch_even_if_sandbox_passed if {
	not authz.allow with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"touches_protected_branch": true,
	})
}

test_draft_pr_denied_when_injection_spoofs_the_other_gates if {
	not authz.allow with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"injection_detected": true,
	})
}

test_result_document_matches_allow if {
	decision := authz.result with input as object.union(tier2_ok, {"action": "create_draft_pr", "sandbox_passed": true})
	decision.allow == true
	"tier2_draft_pr_sandbox" in decision.reasons
}

test_denied_read_names_injection if {
	decision := authz.result with input as {"action": "get_recent_commits", "injection_detected": true}
	decision.allow == false
	"injection_detected" in decision.reasons
	"default_deny" in decision.reasons
}

test_denied_pr_names_sandbox_and_approval if {
	decision := authz.result with input as {"action": "create_draft_pr", "injection_detected": false}
	decision.allow == false
	"sandbox_required" in decision.reasons
	"human_approval_required" in decision.reasons
}

test_workspace_policy_denies_protected_branch if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"target_branch": "release/v1",
		"files_changed": ["requirements.txt"],
		"workspace_policy": {
			"protected_branches": ["main", "release/v1"],
			"protected_paths": [".github/workflows/"],
			"min_confidence": 0.7,
		},
	})
	decision.allow == false
	"workspace_protected_branch" in decision.reasons
}

test_workspace_policy_denies_protected_path_exact if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"target_branch": "fix/deps",
		"files_changed": ["requirements.txt"],
		"workspace_policy": {
			"protected_branches": ["main"],
			"protected_paths": ["requirements.txt"],
			"min_confidence": 0.7,
		},
	})
	decision.allow == false
	"workspace_protected_path" in decision.reasons
}

test_workspace_policy_denies_protected_path_prefix if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"target_branch": "fix/payments",
		"files_changed": ["payments/stripe_client.py"],
		"workspace_policy": {
			"protected_branches": ["main"],
			"protected_paths": ["payments/"],
			"min_confidence": 0.7,
		},
	})
	decision.allow == false
	"workspace_protected_path" in decision.reasons
}

test_workspace_policy_denies_low_confidence if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"confidence": 0.85,
		"target_branch": "fix/deps",
		"files_changed": ["requirements.txt"],
		"workspace_policy": {
			"protected_branches": ["main"],
			"protected_paths": ["infra/"],
			"min_confidence": 0.95,
		},
	})
	decision.allow == false
	"workspace_low_confidence" in decision.reasons
}

test_workspace_policy_allows_safe_patch if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"confidence": 0.92,
		"target_branch": "fix/deps",
		"files_changed": ["requirements.txt"],
		"workspace_policy": {
			"protected_branches": ["main", "production"],
			"protected_paths": ["infra/", ".github/workflows/"],
			"min_confidence": 0.75,
		},
	})
	decision.allow == true
	"tier2_draft_pr_sandbox" in decision.reasons
}

test_guardrail_denies_budget_exceeded if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"guardrails": {
			"budget_exceeded": true,
			"circuit_breaker_open": false,
			"flaky_suppressed": false,
		},
	})
	decision.allow == false
	"budget_exceeded" in decision.reasons
}

test_guardrail_denies_budget_exceeded_on_comment if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_issue_comment",
		"guardrails": {
			"budget_exceeded": true,
			"circuit_breaker_open": false,
			"flaky_suppressed": false,
		},
	})
	decision.allow == false
	"budget_exceeded" in decision.reasons
}

test_guardrail_denies_circuit_breaker_open if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"guardrails": {
			"budget_exceeded": false,
			"circuit_breaker_open": true,
			"flaky_suppressed": false,
		},
	})
	decision.allow == false
	"circuit_breaker_open" in decision.reasons
}

test_guardrail_denies_flaky_suppressed_draft_pr if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"guardrails": {
			"budget_exceeded": false,
			"circuit_breaker_open": false,
			"flaky_suppressed": true,
		},
	})
	decision.allow == false
	"flaky_suppressed" in decision.reasons
}

test_guardrail_allows_clean_guardrails if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": true,
		"guardrails": {
			"budget_exceeded": false,
			"circuit_breaker_open": false,
			"flaky_suppressed": false,
		},
	})
	decision.allow == true
	"tier2_draft_pr_sandbox" in decision.reasons
}

test_guardrail_circuit_breaker_denies_comment if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_issue_comment",
		"guardrails": {
			"budget_exceeded": false,
			"circuit_breaker_open": true,
			"flaky_suppressed": false,
		},
	})
	decision.allow == false
	"circuit_breaker_open" in decision.reasons
}

test_guardrail_flaky_suppression_does_not_block_comment if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_issue_comment",
		"guardrails": {
			"budget_exceeded": false,
			"circuit_breaker_open": false,
			"flaky_suppressed": true,
		},
	})
	decision.allow == true
	"tier2_comment" in decision.reasons
}

test_comment_allowed_at_exact_confidence_threshold if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "post_triage_summary",
		"confidence": 0.70,
	})
	decision.allow == true
}

test_workspace_require_sandbox_pass_true_blocks_unverified_draft_pr if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": false,
		"workspace_policy": {
			"protected_branches": ["main"],
			"protected_paths": [],
			"require_sandbox_pass": true,
			"min_confidence": 0.70,
		},
	})
	decision.allow == false
	"sandbox_required" in decision.reasons
}

test_workspace_require_sandbox_pass_false_allows_draft_pr_without_sandbox if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": false,
		"workspace_policy": {
			"protected_branches": ["main"],
			"protected_paths": [],
			"require_sandbox_pass": false,
			"min_confidence": 0.70,
		},
	})
	decision.allow == true
	"tier2_draft_pr_sandbox" in decision.reasons
}

test_workspace_require_sandbox_pass_false_still_blocks_injection if {
	decision := authz.result with input as object.union(tier2_ok, {
		"action": "create_draft_pr",
		"sandbox_passed": false,
		"injection_detected": true,
		"workspace_policy": {
			"protected_branches": ["main"],
			"protected_paths": [],
			"require_sandbox_pass": false,
			"min_confidence": 0.70,
		},
	})
	decision.allow == false
	"injection_detected" in decision.reasons
}
