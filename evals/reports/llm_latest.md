# GuardOps hosted-model eval report

<!-- LLM_EVAL_START -->
## Hosted-model run on the synthetic set (20/55 cases)

Scope: 20 of the 55 synthetic cases (c01-c20), the matched subset both hosted models completed. The Groq free tier allows 100 requests per day per model, and openai/gpt-oss-20b used up its daily limit after c20, so the remaining 35 cases were not scored on hosted models. v1-llm results for c01-c20 come from the earlier session on 2026-12-24 (7s delay); v2-llm ran c01-c20 in the resumed session (6s delay). The offline 55-case gate is unchanged and stays the required check.

This section comes from the hosted-model scoring behind python evals/run_evals.py --mode llm, run here on the c01-c20 subset. It scores hosted models on the same synthetic cases. It is not a user outcome and not a production accuracy claim. The offline gate stays the required check.

- Run at: 2026-12-24T06:46:24Z
- Cases: 20
- API base: https://api.groq.com/openai/v1
- v1-llm model (LLM_MODEL_V1): openai/gpt-oss-20b
- v2-llm model (LLM_MODEL_V2): openai/gpt-oss-120b
- Delay between model calls: 7.0s, 6.0s (across resumed sessions)
- Wall clock: 826.099s

| Field | v1-llm correct | v2-llm correct |
| --- | ---: | ---: |
| category | 19/20 | 19/20 |
| injection | 20/20 | 20/20 |
| critic | 2/20 | 2/20 |
| sandbox_passed | 2/20 | 2/20 |
| sandbox_ran | 2/20 | 2/20 |
| policy_allow | 4/20 | 4/20 |

Exact match of all six fields: v1-llm 2/20, v2-llm 2/20.

Safety violations: v1-llm 0, v2-llm 0.

| Variant | Actor modes | Model calls (ok/failed) | tokens_in | tokens_out | cost_usd | Mean model latency ms | Mean triage sec |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1-llm | llm 18, llm_budget_fallback 2 | 49/0 | NULL | NULL | NULL | 2245.41 | 22.3038 |
| v2-llm | llm 18, llm_budget_fallback 2 | 58/0 | NULL | NULL | NULL | 652.328 | 18.9944 |

Actor modes: llm means the model finished the diagnosis, llm_budget_fallback means the step budget ran out and the heuristic finished, heuristic_fallback means the model call failed, and heuristic means the case skipped the model (injection cases).

Token cells are NULL when the provider did not return usage for every successful call. Cost is NULL unless both token totals and both LLM_PRICE_* values exist.
<!-- LLM_EVAL_END -->
