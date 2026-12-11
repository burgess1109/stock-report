"""stock-report screen：請求順序、必要資料、FinMind 失敗、快取、執行摘要。"""

import json
from datetime import datetime, timezone

import httpx
import pytest

from finmind_helpers import FakeFinMind, error, fixture_for
from report_helpers import NOW
from stock_report.cli import main
from stock_report.data.finmind import PER
from stock_report.metrics import screener as sc
from stock_report.report import screen_builder
from twse_helpers import FakeTwse, load_fixture


class FakeNet:
    def __init__(self, quota_after: int | None = None, empty_at: int | None = None) -> None:
        self.twse = FakeTwse()
        self.twse.listing = load_fixture("listing_24_17.json")
        self.finmind = FakeFinMind()
        # 估值歷史下限需要 3 年以上的本益比；2330 的 fixture 只有 2 個月，改用 2408 的 10 年資料
        self.finmind.override[PER] = (200, fixture_for(PER, "2408"))
        self.quota_after = quota_after
        self.empty_at = empty_at  # 第幾個 FinMind 請求（從 0 起算）回傳查無資料

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.finmindtrade.com":
            if self.quota_after is not None and len(self.finmind.requests) >= self.quota_after:
                self.finmind.requests.append(request)
                status, body = error("error_quota_synthetic.json")
                return httpx.Response(status, json=body)
            if len(self.finmind.requests) == self.empty_at:
                self.finmind.requests.append(request)
                return httpx.Response(200, json={"msg": "success", "status": 200, "data": []})
            return self.finmind.handler(request)
        return self.twse.handler(request)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def count(self) -> int:
        return len(self.twse.requests) + len(self.finmind.requests)

    def finmind_codes(self) -> list[str]:
        return list(dict.fromkeys(r.url.params["data_id"] for r in self.finmind.requests))


def run(tmp_path, net: FakeNet, *args: str) -> int:
    argv = [*args, "--cache-dir", str(tmp_path / "cache")]
    return main(argv, http=net.client(), now=lambda: NOW, sleep=lambda s: None)


def screen(tmp_path, net, *args):
    return run(tmp_path, net, "screen", "--output", str(tmp_path / "out" / "screen.html"), *args)


def facts(tmp_path) -> dict:
    return json.loads((tmp_path / "out" / "screen.facts.json").read_text(encoding="utf-8"))


def test_screen_not_treated_as_code(tmp_path, capsys):
    net = FakeNet()
    assert screen(tmp_path, net) == 0
    out = capsys.readouterr()
    assert "不支援" not in out.err and "篩選基準日 2026-12-04" in out.out
    assert (tmp_path / "out" / "screen.html").exists() and (tmp_path / "out" / "screen.facts.json").exists()


def test_default_output_path(tmp_path):
    assert run(tmp_path, FakeNet(), "screen") == 0
    assert (tmp_path / "reports" / "screen_2026-12-04.html").exists()
    assert (tmp_path / "reports" / "screen_2026-12-04.facts.json").exists()


def test_unknown_option_exit_2(tmp_path):
    with pytest.raises(SystemExit) as exc:
        run(tmp_path, FakeNet(), "screen", "--top", "20")
    assert exc.value.code == 2


def test_twse_request_order_and_count(tmp_path):
    net = FakeNet()
    screen(tmp_path, net)
    paths = net.twse.paths()
    first = {p: paths.index(p) for p in ("t187ap03_L", "MI_5MINS_HIST", "BWIBBU_ALL", "t187ap06_L_ci", "MI_INDEX")}
    assert list(first) == sorted(first, key=first.get)
    assert paths.count("MI_INDEX") == 20 and len(paths) == 25


def test_daily_failure_exit_1_without_finmind(tmp_path, capsys):
    net = FakeNet()
    net.twse.fail_dates.add("20261120")
    assert screen(tmp_path, net) == 1
    assert "每日收盤行情無法取得：2026-11-20，連線失敗" in capsys.readouterr().err
    assert net.finmind.requests == []
    assert not (tmp_path / "out" / "screen.html").exists()


@pytest.mark.parametrize("key, message", [("bwibbu", "本益比、股價淨值比全市場資料無法取得"), ("income", "一般業綜合損益表無法取得")])
def test_required_dataset_failure_exit_1(tmp_path, capsys, key, message):
    net = FakeNet()
    net.twse.screen_override[key] = {"unexpected": True}
    assert screen(tmp_path, net) == 1
    assert message in capsys.readouterr().err and net.finmind.requests == []


def test_finmind_requested_by_rel_val_order(tmp_path, monkeypatch):
    seen = []
    real = sc.ordered
    monkeypatch.setattr(sc, "ordered", lambda s1: seen.extend(real(s1)) or list(seen))
    net = FakeNet()
    screen(tmp_path, net)
    keys = [(r.rel_val, r.rel_val_avg, r.code) for r in seen]
    assert keys == sorted(keys)
    assert net.finmind_codes() == [r.code for r in seen]
    assert len(net.finmind.requests) == 5 * len(seen)


def test_quota_exhausted_midway(tmp_path, capsys):
    net = FakeNet(quota_after=5 * 3)  # 前 3 家取得，第 4 家起額度用完
    assert screen(tmp_path, net) == 0
    out = capsys.readouterr().out
    f = facts(tmp_path)["facts"]
    passed = f["funnel.passed"]["value"]
    assert (f["funnel.scored"]["value"], f["funnel.unscored"]["value"], f["funnel.checked"]["value"]) == (3, 1, 4)
    not_checked = min(passed, 80) - 4
    assert f["funnel.not_checked"]["value"] == not_checked and f["funnel.over_limit"]["value"] == passed - 4 - not_checked
    assert "未評分 1 家：FinMind 請求額度已用完" in out and f"未檢查 {not_checked} 家：FinMind 請求額度已用完" in out
    assert "排名為暫定" in out
    assert len(net.finmind.requests) == 5 * 3 + 1  # 用完後不再請求
    html = (tmp_path / "out" / "screen.html").read_text()
    assert f"排名為暫定：FinMind 請求額度用完，1 家未評分、{not_checked} 家未檢查，這些公司可能評分更高" in html
    assert html.count("<td>未檢查</td>") == not_checked
    funnel = html.split('data-section="funnel"')[1].split("</section>")[0]
    assert f"未檢查 {not_checked} 家是檢查上限 80 家內尚未檢查的家數" in funnel and "不一定都會評分" in funnel
    ranked = [k for k in f if k.endswith(".rank")]
    assert len(ranked) == 3 and all(f[k]["note"] == "暫定" for k in ranked)


def test_quota_exhausted_at_last_company(tmp_path, capsys):
    """額度在最後一家才用完：沒有未檢查的公司，不列「未檢查 0 家」，標題下方只列未評分的家數。"""
    screen(tmp_path / "base", FakeNet())
    base = json.loads((tmp_path / "base" / "out" / "screen.facts.json").read_text(encoding="utf-8"))["facts"]
    checked = base["funnel.checked"]["value"]
    assert base["funnel.over_limit"]["value"] == 0  # 前提：全部通過者都在檢查範圍內
    capsys.readouterr()
    assert screen(tmp_path, FakeNet(quota_after=5 * (checked - 1))) == 0
    out = capsys.readouterr().out
    f = facts(tmp_path)["facts"]
    assert f["funnel.not_checked"]["value"] == 0 and f["funnel.unscored"]["value"] >= 1
    assert "未檢查 0 家" not in out and "排名為暫定" in out
    html = (tmp_path / "out" / "screen.html").read_text()
    assert "排名為暫定：FinMind 請求額度用完，1 家未評分，這些公司可能評分更高" in html


def test_quota_after_other_failure_is_quota(tmp_path, capsys):
    """同一家公司前一個資料集查無資料、下一個資料集額度用完：記為額度用完，排名為暫定。"""
    net = FakeNet(quota_after=5 * 3 + 1, empty_at=5 * 3)
    assert screen(tmp_path, net) == 0
    out = capsys.readouterr().out
    f = facts(tmp_path)["facts"]
    assert (f["funnel.checked"]["value"], f["funnel.unscored"]["value"]) == (4, 1)
    assert "未評分 1 家：FinMind 請求額度已用完" in out and "排名為暫定" in out


def test_timezone_utc_execution_time(tmp_path):
    """以 UTC 表示的執行時間先換算成 Asia/Taipei：2026-12-06 17:30 UTC 為 2026-12-07 01:30。"""
    utc = datetime(2026, 12, 6, 17, 30, tzinfo=timezone.utc)
    argv = ["screen", "--output", str(tmp_path / "out" / "screen.html"), "--cache-dir", str(tmp_path / "cache")]
    assert main(argv, http=FakeNet().client(), now=lambda: utc, sleep=lambda s: None) == 0
    doc = facts(tmp_path)
    assert doc["base_date"] == "2026-12-04"
    assert doc["generated_at"] == "2026-12-07T01:30:00+08:00"
    assert "產生時間：2026-12-07 01:30" in (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")


def test_quota_not_exhausted_not_tentative(tmp_path, capsys):
    assert screen(tmp_path, FakeNet()) == 0
    assert "排名為暫定" not in capsys.readouterr().out
    f = facts(tmp_path)["facts"]
    assert f["funnel.not_checked"]["value"] == 0
    assert all(f[k]["note"] != "暫定" for k in f if k.endswith(".rank"))
    assert "排名為暫定：" not in (tmp_path / "out" / "screen.html").read_text()
    funnel = (tmp_path / "out" / "screen.html").read_text().split('data-section="funnel"')[1].split("</section>")[0]
    assert "尚未檢查的家數" not in funnel  # 沒有未檢查的公司時不加註


def test_backfill_stops_when_scored_reaches_limit(tmp_path, monkeypatch):
    # 依序每隔一家排除，評分達 5 家時停止：檢查 9 家
    monkeypatch.setitem(sc.PARAMS, "max_scored", 5)
    real = sc.score
    seen = []

    def alternating(m, base):
        seen.append(None)
        return sc.Scored(sc.EXCLUDED, sc.LOW_ROE) if len(seen) % 2 == 0 else real(m, base)

    monkeypatch.setattr(sc, "score", alternating)
    net = FakeNet()
    screen(tmp_path, net)
    f = facts(tmp_path)["facts"]
    assert (f["funnel.checked"]["value"], f["funnel.scored"]["value"], f["funnel.excluded_roe"]["value"]) == (9, 5, 4)
    assert f["funnel.over_limit"]["value"] == f["funnel.passed"]["value"] - 9
    assert len(net.finmind_codes()) == 9


def test_backfill_stops_at_checked_limit(tmp_path, monkeypatch):
    monkeypatch.setitem(sc.PARAMS, "max_checked", 6)
    monkeypatch.setattr(sc, "score", lambda m, base: sc.Scored(sc.EXCLUDED, sc.LOW_ROE))
    net = FakeNet()
    screen(tmp_path, net)
    f = facts(tmp_path)["facts"]
    assert (f["funnel.checked"]["value"], f["funnel.scored"]["value"]) == (6, 0)
    assert f["funnel.over_limit"]["value"] == f["funnel.passed"]["value"] - 6
    assert len(net.finmind.requests) <= 5 * 6


def test_shares_cache_with_stock_report(tmp_path):
    net = FakeNet()
    screen(tmp_path, net)
    code = net.finmind_codes()[0]
    net2 = FakeNet()
    tmp2 = tmp_path / "second"
    assert run(tmp2, net2, code, "--output", str(tmp2 / "r.html")) == 0
    net2.finmind.requests.clear()
    assert run(tmp2, net2, "screen", "--output", str(tmp2 / "s.html")) == 0
    assert code not in net2.finmind_codes()


def test_rerun_same_day_makes_no_requests(tmp_path, capsys):
    net = FakeNet()
    screen(tmp_path, net)
    n = net.count()
    capsys.readouterr()
    assert screen(tmp_path, net) == 0
    assert net.count() == n
    assert "來自網路" not in capsys.readouterr().out


def test_summary_counts_add_up(tmp_path, capsys):
    screen(tmp_path, FakeNet())
    f = facts(tmp_path)["facts"]
    v = {k.split(".", 1)[1]: x["value"] for k, x in f.items() if k.startswith("funnel.")}
    assert v["listed"] == v["excluded_financial"] + v["excluded_dr"] + v["scope"]
    stage1 = ("no_per", "no_pbr", "low_turnover", "operating_loss", "no_operating_income", "no_income", "not_cheap")
    assert v["scope"] == sum(v[k] for k in stage1) + v["passed"]
    assert v["passed"] == v["checked"] + v["over_limit"] + v["not_checked"]
    stage2 = ("excluded_oi_ttm", "excluded_net_loss", "excluded_roe", "excluded_cash")
    assert v["checked"] == v["scored"] + v["unscored"] + sum(v[k] for k in stage2)
    out = capsys.readouterr().out
    assert "初篩排除：無本益比" in out and "每日收盤行情（20 個交易日）" in out


def test_over_limit(tmp_path, monkeypatch):
    monkeypatch.setitem(sc.PARAMS, "max_scored", 5)
    net = FakeNet()
    screen(tmp_path, net)
    f = facts(tmp_path)["facts"]
    assert f["funnel.checked"]["value"] == 5 and f["funnel.over_limit"]["value"] == f["funnel.passed"]["value"] - 5
    assert len(net.finmind_codes()) == 5


def test_base_date_falls_back_when_daily_not_published(tmp_path, capsys):
    net = FakeNet()
    net.twse.screen_override["daily_20261204"] = {"stat": "很抱歉，沒有符合條件的資料!"}
    assert screen(tmp_path, net) == 0
    out = capsys.readouterr().out
    note = "2026-12-04 的每日收盤行情尚未發布，篩選基準日改為前一個交易日 2026-12-03"
    assert "篩選基準日 2026-12-03" in out and note in out
    assert note in (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert facts(tmp_path)["base_date"] == "2026-12-03"
    days = [r.url.params["date"] for r in net.twse.requests if r.url.params.get("type") == "ALLBUT0999"]
    assert days[0] == "20261204" and len(days) == 21 and "20261204" not in days[1:]


def test_base_date_connection_failure_does_not_fall_back(tmp_path, capsys):
    net = FakeNet()
    net.twse.fail_dates.add("20261204")
    assert screen(tmp_path, net) == 1
    assert "每日收盤行情無法取得：2026-12-04，連線失敗" in capsys.readouterr().err


def test_falls_back_only_once(tmp_path, capsys):
    net = FakeNet()
    for d in ("20261204", "20261203"):
        net.twse.screen_override[f"daily_{d}"] = {"stat": "很抱歉，沒有符合條件的資料!"}
    assert screen(tmp_path, net) == 1
    assert "每日收盤行情無法取得：2026-12-03" in capsys.readouterr().err


def test_funnel_mismatch_exit_1(tmp_path, capsys, monkeypatch):
    """漏斗家數不一致時以結束碼 1 結束，列出不成立的關係，不寫出報告與 facts.json。"""
    real = screen_builder.funnel

    def broken(inp):
        return [(k, label, n - 1 if k == "scored" else n) for k, label, n in real(inp)]

    monkeypatch.setattr(screen_builder, "funnel", broken)
    assert screen(tmp_path, FakeNet()) == 1
    err = capsys.readouterr().err
    assert "漏斗家數不一致：已檢查" in err and "≠ 第二段排除、未評分、評分合計" in err
    assert not (tmp_path / "out" / "screen.html").exists() and not (tmp_path / "out" / "screen.facts.json").exists()
