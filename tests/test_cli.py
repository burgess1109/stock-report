import httpx
import pytest

from finmind_helpers import FakeFinMind, error
from report_helpers import NOW
from stock_report.cli import main
from stock_report.data.finmind import REVENUE
from twse_helpers import FakeTwse


class FakeNet:
    def __init__(self) -> None:
        self.twse = FakeTwse()
        self.finmind = FakeFinMind()

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.finmindtrade.com":
            return self.finmind.handler(request)
        return self.twse.handler(request)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def count(self) -> int:
        return len(self.twse.requests) + len(self.finmind.requests)


def run(tmp_path, net: FakeNet, *args: str) -> int:
    argv = [*args, "--cache-dir", str(tmp_path / "cache")]
    return main(argv, http=net.client(), now=lambda: NOW, sleep=lambda s: None)


def test_success(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)
    net = FakeNet()
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    text = capsys.readouterr().out
    assert out.exists() and "<!doctype html>" in out.read_text()
    assert f"報告：{out}" in text
    assert "匿名" in text
    assert "個股日成交：成功（來自網路）" in text


def test_default_output_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run(tmp_path, FakeNet(), "2330") == 0
    assert (tmp_path / "reports" / "2330_2026-12-04.html").exists()


def test_missing_code_exit_2(tmp_path):
    with pytest.raises(SystemExit) as exc:
        run(tmp_path, FakeNet())
    assert exc.value.code == 2


def test_unsupported_code_exit_3(tmp_path, capsys):
    net = FakeNet()
    assert run(tmp_path, net, "6488", "--output", str(tmp_path / "r.html")) == 3
    assert not (tmp_path / "r.html").exists()
    assert net.twse.stock_day_months() == []
    assert "上市公司清單" in capsys.readouterr().err


def test_stock_day_failure_exit_1(tmp_path, capsys):
    net = FakeNet()
    net.twse.fail_months.add("202605")
    assert run(tmp_path, net, "2330", "--output", str(tmp_path / "r.html")) == 1
    assert not (tmp_path / "r.html").exists()
    assert "日成交無法取得" in capsys.readouterr().err


def test_revenue_quota_still_produces_report(tmp_path, capsys):
    net = FakeNet()
    net.finmind.override[REVENUE] = error("error_quota_synthetic.json")
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    text = capsys.readouterr().out
    assert "月營收：無法取得：FinMind 請求額度已用完" in text
    assert "三大法人買賣超：成功" in text
    assert "無法取得：FinMind 請求額度已用完" in out.read_text()


def test_rerun_same_window_makes_no_requests(tmp_path, capsys):
    net = FakeNet()
    out = str(tmp_path / "r.html")
    run(tmp_path, net, "2330", "--output", out)
    n = net.count()
    capsys.readouterr()
    assert run(tmp_path, net, "2330", "--output", out) == 0
    assert net.count() == n
    text = capsys.readouterr().out
    assert "來自網路" not in text
    assert "上市公司清單：成功（來自快取）" in text


def test_token_not_printed_or_written(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("FINMIND_TOKEN", "SECRET-TOKEN-1")
    net = FakeNet()
    out = tmp_path / "r.html"
    run(tmp_path, net, "2330", "--output", str(out))
    assert "SECRET-TOKEN-1" not in capsys.readouterr().out
    assert "SECRET-TOKEN-1" not in out.read_text()
    for f in (tmp_path / "cache").rglob("*.json"):
        assert "SECRET-TOKEN-1" not in f.read_text()
    assert net.finmind.requests[0].headers["Authorization"] == "Bearer SECRET-TOKEN-1"


def test_default_http_client_headers_are_valid():
    # HTTP header 只能是 ASCII；預設 client 必須能建立
    from stock_report.cli import USER_AGENT

    USER_AGENT.encode("ascii")
    httpx.Client(headers={"User-Agent": USER_AGENT}).close()


def test_unexpected_error_exit_1_single_line(tmp_path, capsys, monkeypatch):
    import stock_report.cli as cli

    def boom(*a, **k):
        raise RuntimeError("壞掉了")

    monkeypatch.setattr(cli, "build_context", boom)
    assert run(tmp_path, FakeNet(), "2330", "--output", str(tmp_path / "r.html")) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("錯誤：")
    assert "Traceback" not in "\n".join(err)


def test_malformed_finmind_data_still_produces_report(tmp_path, capsys):
    from stock_report.data.finmind import PER

    net = FakeNet()
    net.finmind.override[PER] = (200, {"msg": "success", "status": 200, "data": [{"date": "N/A", "PER": 1, "PBR": 1, "dividend_yield": 1}]})
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    assert "本益比／淨值比／殖利率：無法取得：資料格式異常" in capsys.readouterr().out
    assert "無法取得：資料格式異常" in out.read_text()


def test_stale_status_shown_in_summary_and_report(tmp_path, capsys):
    from datetime import timedelta

    net = FakeNet()
    out = tmp_path / "r.html"
    run(tmp_path, net, "2330", "--output", str(out))
    net.twse.fail_all = True
    later = NOW + timedelta(days=3)  # 下個交易日盤後，本月快取已過期
    capsys.readouterr()
    code = main(["2330", "--output", str(out), "--cache-dir", str(tmp_path / "cache")], http=net.client(), now=lambda: later, sleep=lambda s: None)
    assert code == 0
    text = capsys.readouterr().out
    assert "個股日成交：成功（使用過期快取" in text
    assert "使用過期快取" in out.read_text()


def test_client_closed_when_owned(monkeypatch, tmp_path):
    import stock_report.cli as cli

    closed = []

    class Spy(httpx.Client):
        def close(self):
            closed.append(True)
            super().close()

    monkeypatch.setattr(cli.httpx, "Client", Spy)
    monkeypatch.setattr(cli, "_run", lambda *a: 0)
    assert cli.main(["2330", "--cache-dir", str(tmp_path)]) == 0
    assert closed == [True]


def test_token_from_dotenv_used_and_not_leaked(tmp_path, capsys):
    from pathlib import Path

    Path(".env").write_text("FINMIND_TOKEN=DOTENV-SECRET\n")  # conftest 已切換到 tmp_path
    net = FakeNet()
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    text = capsys.readouterr().out
    assert "匿名" not in text and "DOTENV-SECRET" not in text
    assert net.finmind.requests[0].headers["Authorization"] == "Bearer DOTENV-SECRET"
    assert "DOTENV-SECRET" not in out.read_text()


def test_statement_quota_still_produces_report(tmp_path, capsys):
    from stock_report.data.finmind import INCOME

    net = FakeNet()
    net.finmind.override[INCOME] = error("error_quota_synthetic.json")
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    text = capsys.readouterr().out
    assert "損益表：無法取得：FinMind 請求額度已用完" in text
    # 額度用完後不再請求，後續延伸資料集同樣標示
    for name in ("資產負債表", "現金流量表", "外資持股", "融券與借券賣出餘額"):
        assert f"{name}：無法取得：FinMind 請求額度已用完" in text
    assert "月營收：成功" in text
    html = out.read_text()
    assert "損益表無法取得：FinMind 請求額度已用完" in html


def test_summary_lists_extended_datasets(tmp_path, capsys):
    net = FakeNet()
    assert run(tmp_path, net, "2330", "--output", str(tmp_path / "r.html")) == 0
    text = capsys.readouterr().out
    for name in ("損益表", "資產負債表", "現金流量表", "外資持股", "融券與借券賣出餘額"):
        assert f"{name}：成功（來自網路）" in text


# ---- add-market-context ----


def wide_net() -> FakeNet:
    """上市公司清單換成產業別 24、17 共 127 家，讓 2330 有 5 家同業可選。"""
    from twse_helpers import load_fixture

    net = FakeNet()
    net.twse.listing = load_fixture("listing_24_17.json")
    return net


def finmind_codes(net: FakeNet) -> list[str]:
    return [r.url.params["data_id"] for r in net.finmind.requests]


def test_market_and_peer_request_order(tmp_path, capsys):
    net = wide_net()
    assert run(tmp_path, net, "2330", "--output", str(tmp_path / "r.html")) == 0
    codes = finmind_codes(net)
    assert codes[:10] == ["2330"] * 10
    peers = codes[10:]
    assert len(peers) == 20 and "2330" not in peers  # 5 家 × 4 個資料集
    order = net.twse.paths()
    assert order.index("STOCK_DAY_ALL") > max(i for i, p in enumerate(order) if p in ("MI_5MINS_HIST", "MI_INDEX"))
    text = capsys.readouterr().out
    assert "加權指數：成功" in text and "類股指數（半導體類指數）：成功" in text
    assert "同業資料取得狀態：" in text


def test_peer_quota_exhausted_midway(tmp_path, capsys):
    net = wide_net()
    orig = net.finmind.handler
    seen = {"peer": 0}

    def handler(request):
        if request.url.params["data_id"] != "2330":
            seen["peer"] += 1
            if seen["peer"] > 4:  # 第 2 家同業的第一個請求起額度用完
                net.finmind.requests.append(request)
                status, body = error("error_quota_synthetic.json")
                return httpx.Response(status, json=body)
        return orig(request)

    net.finmind.handler = handler
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    text = capsys.readouterr().out
    lines = [l for l in text.split("同業資料取得狀態：")[1].splitlines() if l.strip().startswith(("2", "3"))]
    assert lines[0].endswith("：成功")
    assert all("FinMind 請求額度已用完" in l for l in lines[1:5])
    assert seen["peer"] == 5  # 額度用完後不再發出請求
    assert "損益表：成功" in text  # 本股不受影響


def test_closes_unavailable_no_peer_requests(tmp_path, capsys):
    net = wide_net()
    orig = net.twse.handler

    def handler(request):
        if request.url.path.endswith("STOCK_DAY_ALL"):
            net.twse.requests.append(request)
            raise httpx.ConnectError("boom", request=request)
        return orig(request)

    net.twse.handler = handler
    assert run(tmp_path, net, "2330", "--output", str(tmp_path / "r.html")) == 0
    assert finmind_codes(net) == ["2330"] * 10
    assert "全市場收盤行情：無法取得：連線失敗" in capsys.readouterr().out


def test_taiex_failure_exit_0(tmp_path, capsys):
    net = wide_net()
    orig = net.twse.handler

    def handler(request):
        if request.url.path.endswith("MI_5MINS_HIST"):
            net.twse.requests.append(request)
            raise httpx.ConnectError("boom", request=request)
        return orig(request)

    net.twse.handler = handler
    assert run(tmp_path, net, "2330", "--output", str(tmp_path / "r.html")) == 0
    assert "加權指數：無法取得：連線失敗" in capsys.readouterr().out


def test_market_rerun_no_requests(tmp_path):
    net = wide_net()
    out = str(tmp_path / "r.html")
    run(tmp_path, net, "2330", "--output", out)
    n = net.count()
    assert run(tmp_path, net, "2330", "--output", out) == 0
    assert net.count() == n


def test_market_short_rows_still_exit_0(tmp_path, capsys):
    from twse_helpers import load_fixture

    net = wide_net()
    bad = load_fixture("taiex_202612.json")
    bad["data"][0] = bad["data"][0][:2]
    net.twse.status_override["taiex_202612"] = bad
    out = tmp_path / "r.html"
    assert run(tmp_path, net, "2330", "--output", str(out)) == 0
    text = capsys.readouterr().out
    assert "加權指數：無法取得" in text and "欄位數不足" in text
    assert "類股指數（半導體類指數）：未取得（加權指數無法取得）" in text
    assert out.exists()


def test_sector_skipped_reason_base_date_missing(tmp_path, capsys):
    from twse_helpers import load_fixture

    net = wide_net()
    body = load_fixture("taiex_202612.json")
    body["data"] = [r for r in body["data"] if r[0] != "115/12/04"]  # 加權指數尚無報告基準日
    net.twse.status_override["taiex_202612"] = body
    assert run(tmp_path, net, "2330", "--output", str(tmp_path / "r.html")) == 0
    text = capsys.readouterr().out
    assert "加權指數：成功" in text
    assert "類股指數（半導體類指數）：未取得（加權指數查無報告基準日）" in text


# ---- add-ai-advisor ----


def test_facts_written_next_to_report(tmp_path, capsys):
    import json
    import re

    from stock_report.ai.facts import sha256

    out = tmp_path / "a.html"
    assert run(tmp_path, wide_net(), "2330", "--output", str(out)) == 0
    facts_file = tmp_path / "a.facts.json"
    assert facts_file.exists()
    data = json.loads(facts_file.read_text())
    assert data["schema_version"] == 1 and data["report"] == "a.html"
    assert data["facts"]["ma.20"]["source"] == "臺灣證券交易所 STOCK_DAY"
    html = out.read_text()
    meta = re.search(r'<meta name="facts-sha256" content="([0-9a-f]{64})">', html).group(1)
    assert meta == sha256(facts_file.read_text())
    assert "<!--AI-SECTIONS-->" in html
    assert f"事實清單：{facts_file}" in capsys.readouterr().out


def test_default_facts_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run(tmp_path, wide_net(), "2330") == 0
    assert (tmp_path / "reports" / "2330_2026-12-04.facts.json").exists()
