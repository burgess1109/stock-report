"""CI 的 OpenSpec 判斷（scripts/check_openspec_gate.py）。規則見 CONTRIBUTING.md「CI 檢查」。"""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_openspec_gate", ROOT / "scripts" / "check_openspec_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

TEMPLATE = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
CODE = ["src/stock_report/cli.py"]


def fill(no_behavior: str | None = None, openspec: bool = False) -> str:
    body = TEMPLATE
    if no_behavior is not None:
        body = body.replace("- [ ] 不改變系統行為，不需要 OpenSpec。理由：", f"- [x] 不改變系統行為，不需要 OpenSpec。理由：{no_behavior}")
    if openspec:
        body = body.replace("- [ ] 走 OpenSpec", "- [x] 走 OpenSpec")
    return body


@pytest.mark.parametrize("changed", [["README.md"], ["tests/test_cli.py", "AGENTS.md"], []])
def test_no_code_passes(changed):
    assert gate.check(changed, TEMPLATE, [])[0]


@pytest.mark.parametrize("spec", ["openspec/changes/add-x/proposal.md", "openspec/specs/market-data/spec.md"])
def test_code_with_openspec_passes(spec):
    assert gate.check([*CODE, spec], fill(openspec=True), [])[0]


@pytest.mark.parametrize("path", ["src/stock_report/cli.py", ".claude/skills/stock-report/SKILL.md"])
def test_code_without_openspec_fails(path):
    ok, message = gate.check([path], TEMPLATE, [])
    assert not ok and path in message and "CONTRIBUTING.md" in message


def test_no_behavior_with_reason_passes():
    ok, message = gate.check(CODE, fill("修正 2408 財報季別解析錯誤，恢復規格的行為"), [])
    assert ok and "修正 2408" in message


def test_no_behavior_without_reason_fails():
    # 只勾選不寫理由：不得把下一行（## 檢查）當成理由
    assert not gate.check(CODE, fill(""), [])[0]


def test_unchecked_reason_does_not_count():
    body = TEMPLATE.replace("理由：", "理由：只填了理由沒有勾選")
    assert not gate.check(CODE, body, [])[0]


def test_no_spec_label_passes():
    assert gate.check(CODE, TEMPLATE, ["bug", "no-spec"])[0]


def test_openspec_checked_without_spec_files_fails():
    ok, message = gate.check(["README.md"], fill(openspec=True), [])
    assert not ok and "走 OpenSpec" in message


def test_archived_change_counts_as_openspec():
    assert gate.check([*CODE, "openspec/changes/archive/2026-12-08-add-x/tasks.md"], TEMPLATE, [])[0]
