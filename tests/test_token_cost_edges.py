"""Token cost edge cases: negative counts, custom prices, and model-name prefixes."""

from app.guardrails import calculate_token_cost


def test_negative_token_counts_are_clamped_to_zero() -> None:
    assert calculate_token_cost("gpt-4o", -500, -10) == 0.0
    assert calculate_token_cost("gpt-4o", -500, 100_000) == 1.0


def test_none_token_counts_cost_nothing() -> None:
    assert calculate_token_cost("gpt-4o", None, None) == 0.0


def test_explicit_prices_override_the_model_table() -> None:
    cost = calculate_token_cost(
        "heuristic",
        1_000_000,
        1_000_000,
        price_input_per_mtok=1.0,
        price_output_per_mtok=2.0,
    )
    assert cost == 3.0


def test_dated_model_variant_uses_the_base_model_price() -> None:
    plain = calculate_token_cost("gpt-4o-mini", 1_000_000, 0)
    dated = calculate_token_cost("gpt-4o-mini-2024-07-18", 1_000_000, 0)
    assert plain == 0.15
    assert dated == plain


def test_unknown_or_blank_model_defaults_to_free() -> None:
    assert calculate_token_cost("some-unknown-model", 1_000_000, 1_000_000) == 0.0
    assert calculate_token_cost("", 1_000_000, 1_000_000) == 0.0


def test_model_name_matching_ignores_case_and_spaces() -> None:
    assert calculate_token_cost("  GPT-4O ", 100_000, 50_000) == 0.75
