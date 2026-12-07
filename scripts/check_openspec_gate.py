"""PR 的 OpenSpec 判斷：修改 src/ 或 .claude/skills/ 卻沒有修改 openspec/specs/、openspec/changes/ 時，要求說明不改變系統行為。

規則見 CONTRIBUTING.md「CI 檢查」。只依路徑提醒，行為是否真的改變由審查者確認。

用法（CI）：git diff --name-only <base>...HEAD | python scripts/check_openspec_gate.py
PR 描述與 label 由環境變數 PR_BODY、PR_LABELS（逗號分隔）傳入。
"""

from __future__ import annotations

import os
import re
import sys

CODE_PATHS = ("src/", ".claude/skills/")
SPEC_PATHS = ("openspec/specs/", "openspec/changes/")
NO_SPEC_LABEL = "no-spec"
# 理由只取同一行：[ \t]* 不跨行，避免未填理由時誤取下一行的內容
NO_BEHAVIOR_RE = re.compile(r"^[ \t]*[-*][ \t]*\[[xX]\][ \t]*不改變系統行為.*?理由[：:][ \t]*(?P<reason>\S.*)?$", re.M)
OPENSPEC_RE = re.compile(r"^[ \t]*[-*][ \t]*\[[xX]\][ \t]*走 OpenSpec", re.M)


def check(changed: list[str], body: str, labels: list[str]) -> tuple[bool, str]:
    """回傳 (是否通過, 說明)。"""
    code = [f for f in changed if f.startswith(CODE_PATHS)]
    spec = [f for f in changed if f.startswith(SPEC_PATHS)]
    if OPENSPEC_RE.search(body) and not spec:
        return False, "PR 描述勾選了「走 OpenSpec」，但沒有修改 openspec/specs/ 或 openspec/changes/。"
    if not code or spec:
        return True, "通過：" + ("有 OpenSpec 紀錄。" if spec else "沒有修改 src/ 或 .claude/skills/。")
    if NO_SPEC_LABEL in labels:
        return True, f"通過：有 {NO_SPEC_LABEL} label。"
    m = NO_BEHAVIOR_RE.search(body)
    if m and (m.group("reason") or "").strip():
        return True, f"通過：不改變系統行為。理由：{m.group('reason').strip()}"
    files = "\n".join(f"  - {f}" for f in code[:20])
    return False, (
        "這個 PR 修改了下列程式或 skill，但沒有 OpenSpec 紀錄：\n"
        f"{files}\n"
        "請擇一處理：\n"
        "  1. 改變系統行為：依 CONTRIBUTING.md 走 OpenSpec，PR 中加入 openspec/changes/ 或 openspec/specs/ 的修改。\n"
        "  2. 不改變系統行為：在 PR 描述勾選「不改變系統行為」並在「理由：」後寫出理由，或加上 no-spec label。"
    )


def main() -> int:
    changed = [line.strip() for line in sys.stdin if line.strip()]
    labels = [s.strip() for s in os.environ.get("PR_LABELS", "").split(",") if s.strip()]
    ok, message = check(changed, os.environ.get("PR_BODY", ""), labels)
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
