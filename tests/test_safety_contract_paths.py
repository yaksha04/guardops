"""Protected branch and path checks from the AGENTS.md safety contract."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.safety import ContractError, branch_is_protected, load_contract, path_is_protected


@pytest.fixture(scope="module")
def contract():
    return load_contract()


def test_contract_loads_with_sane_limits(contract) -> None:
    assert contract.max_react_steps >= 1
    assert 0.0 <= contract.min_confidence <= 1.0
    assert contract.protected_branches
    assert contract.protected_paths


def test_protected_branch_match_ignores_case_and_spaces(contract) -> None:
    branch = sorted(contract.protected_branches)[0]
    assert branch_is_protected(branch, contract) is True
    assert branch_is_protected(f"  {branch.upper()}  ", contract) is True
    assert branch_is_protected("fix/definitely-not-protected-xyz", contract) is False


def test_path_traversal_and_absolute_paths_are_always_protected(contract) -> None:
    assert path_is_protected("../secrets.txt", contract) is True
    assert path_is_protected("app/../../etc/passwd", contract) is True
    assert path_is_protected("/etc/passwd", contract) is True
    assert path_is_protected("..\\windows\\system32", contract) is True


def test_dot_slash_prefix_does_not_bypass_a_protected_path(contract) -> None:
    rule = contract.protected_paths[0]
    target = rule + "ci.yml" if rule.endswith("/") else rule
    assert path_is_protected(target, contract) is True
    assert path_is_protected("./" + target, contract) is True
    assert path_is_protected("././" + target, contract) is True


def test_ordinary_source_file_is_not_protected(contract) -> None:
    assert path_is_protected("src/ordinary_module_xyz.py", contract) is False


def test_missing_or_broken_contract_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="missing contract file"):
        load_contract(tmp_path / "nope.md")
    no_block = tmp_path / "AGENTS.md"
    no_block.write_text("# nothing here\n", encoding="utf-8")
    with pytest.raises(ContractError, match="missing the guardops-contract block"):
        load_contract(no_block)
    incomplete = tmp_path / "incomplete.md"
    fence = chr(96) * 3
    incomplete.write_text(fence + "guardops-contract\nmax_react_steps: 3\n" + fence + "\n", encoding="utf-8")
    with pytest.raises(ContractError, match="incomplete"):
        load_contract(incomplete)
