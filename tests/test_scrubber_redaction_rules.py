"""Each secret-shaped token the scrubber promises to hide is covered on its own."""

from app.scrubber import redact_secrets, scrub_log

FAKE_PAT = "github_pat_" + "11ABCDEFG0" + "abcdefghij1234567890"
FAKE_SLACK = "xoxb-" + "1234567890-abcdefghij"
FAKE_OPENAI_STYLE = "sk-" + "abcdefghijklmnopqrstuvwxyz"
FAKE_JWT = "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"


def test_github_fine_grained_pat_is_redacted() -> None:
    text, count = redact_secrets(f"GH_TOKEN={FAKE_PAT}")
    assert FAKE_PAT not in text
    assert count >= 1


def test_slack_bot_token_is_redacted() -> None:
    result = scrub_log(f"slack notify failed with {FAKE_SLACK}")
    assert FAKE_SLACK not in result.text
    assert "[REDACTED_SLACK_TOKEN]" in result.text


def test_openai_style_key_is_redacted() -> None:
    result = scrub_log(f"LLM call failed: invalid key {FAKE_OPENAI_STYLE}")
    assert FAKE_OPENAI_STYLE not in result.text
    assert "[REDACTED_API_KEY]" in result.text


def test_jwt_is_redacted() -> None:
    result = scrub_log(f"auth error for session {FAKE_JWT}")
    assert FAKE_JWT not in result.text
    assert "[REDACTED_JWT]" in result.text


def test_aws_secret_assignment_keeps_the_key_name_but_hides_the_value() -> None:
    result = scrub_log("aws_secret_access_key = wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY")
    assert "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY" not in result.text
    assert "aws_secret_access_key=[REDACTED_SECRET]" in result.text


def test_password_assignment_is_redacted_case_insensitively() -> None:
    result = scrub_log("DB connect failed: PASSWORD: hunter2secret")
    assert "hunter2secret" not in result.text
    assert result.redaction_count >= 1
