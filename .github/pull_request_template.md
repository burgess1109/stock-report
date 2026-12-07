## 變更內容

<!-- 說明這個 PR 做了什麼、為什麼要做 -->

## OpenSpec

<!-- 擇一勾選，判斷方式見 CONTRIBUTING.md「要不要走 OpenSpec」 -->

- [ ] 走 OpenSpec：change 名稱 ``（PR 含 change 的 artifacts 與實作，合併前完成封存）
- [ ] 不改變系統行為，不需要 OpenSpec。理由：

## 檢查

- [ ] `uv run pytest -W error` 通過
- [ ] `openspec validate --specs` 通過
- [ ] 沒有加入 `FINMIND_TOKEN`、`.env`、`.cache/`、`reports/`、`records/`、`docs/`
