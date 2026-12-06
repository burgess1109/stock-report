import xml.etree.ElementTree as ET

from report_helpers import sample_prices
from stock_report.metrics import technical as t
from stock_report.report import charts

NS = {"s": "http://www.w3.org/2000/svg"}


def window():
    daily = t.daily_indicators(t.prepare(sample_prices()))
    return daily.tail(120)


def parse(svg: str) -> ET.Element:
    return ET.fromstring(svg)


def test_candle_count_and_colors():
    w = window()
    root = parse(charts.candles(w))
    groups = root.findall(".//s:g", NS)
    candles = [g for g in groups if "candle" in g.get("class", "")]
    assert len(candles) == len(w) == 120
    for g, r in zip(candles, w.itertuples()):
        expected = "up" if r.close > r.open else "down" if r.close < r.open else "flat"
        assert g.get("class") == f"candle {expected}"


def test_only_four_ma_lines_no_ma240():
    root = parse(charts.candles(window()))
    classes = {p.get("class") for p in root.findall(".//s:polyline", NS)}
    names = {c.split()[-1] for c in classes}
    assert names == {"MA5", "MA20", "MA60", "MA120"}
    assert all("MA240" not in c for c in classes)


def test_markers_for_not_comparable_and_note_days():
    w = window()
    markers = {r.date: "不比價" for r in w.itertuples() if r.not_comparable}
    markers.update({r.date: "註記 **" for r in w.itertuples() if r.has_note})
    root = parse(charts.candles(w, markers))
    marks = [g for g in root.findall(".//s:g", NS) if g.get("class") == "marker"]
    assert len(marks) == len(markers)


def test_markers_from_full_sample_within_window():
    # 120 日視窗外的不比價日與註記日不畫標記
    root = parse(charts.candles(window(), {}))
    assert not [g for g in root.findall(".//s:g", NS) if g.get("class") == "marker"]


def test_volume_and_indicator_charts_parse():
    w = window()
    for svg in (
        charts.volume_bars(w),
        charts.lines(w["date"].tolist(), {"K": (w["K"], "--line1")}, 0, 100, "KD"),
        charts.macd_chart(w),
        charts.revenue_bars(["2026-01", "2026-02"], [10.0, 12.0]),
    ):
        root = parse(svg)
        assert root.tag.endswith("svg")


def test_up_bar_uses_up_class():
    w = window()
    root = parse(charts.volume_bars(w))
    bars = [r for r in root.findall(".//s:rect", NS) if "bar" in r.get("class", "")]
    first = w.iloc[0]
    assert bars[0].get("class") == f"bar {charts.direction(first['open'], first['close'])}"
