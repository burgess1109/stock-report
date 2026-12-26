"""篩選設定檔：預設值、部分設定、每一種不合法情況、範例檔。"""

import re
from pathlib import Path

import pytest

from stock_report.metrics import screen_config as scfg
from stock_report.metrics.screen_config import ConfigError, ScreenConfig

EXAMPLE = Path(__file__).parents[1] / "screen.example.toml"


def write(tmp_path: Path, text: str, name: str = "screen.toml") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_default_when_no_file(tmp_path):
    cfg = scfg.load()
    assert cfg == ScreenConfig()
    assert cfg.top == 10 and cfg.path is None and not cfg.has_price and not cfg.explicit


def test_default_path_is_cwd_screen_toml(tmp_path):
    write(tmp_path, "[report]\ntop = 15\n")
    cfg = scfg.load()
    assert cfg.top == 15 and cfg.path == "screen.toml"


def test_partial_only_price_min(tmp_path):
    cfg = scfg.load(write(tmp_path, "[price]\nmin = 10\n"))
    assert cfg.price_min == 10.0 and cfg.price_max is None and cfg.top == 10
    assert cfg.explicit == {"price.min"}


def test_partial_int_and_float_same(tmp_path):
    a = scfg.parse({"price": {"min": 10}}, None)
    b = scfg.parse({"price": {"min": 10.0}}, None)
    assert a == b


def test_explicit_path_kept_as_given(tmp_path):
    (tmp_path / "conf").mkdir()
    write(tmp_path, "[per]\nmax = 15\n", "conf/my.toml")
    cfg = scfg.load(Path("conf/my.toml"))
    assert cfg.path == "conf/my.toml" and cfg.per_max == 15.0


def test_as_dict():
    cfg = scfg.parse({"report": {"top": 20}, "industry": {"only": ["半導體業"]}}, "screen.toml")
    d = cfg.as_dict()
    assert d["path"] == "screen.toml" and d["top"] == 20 and d["price_min"] is None
    assert d["industry_only"] == ["半導體業"] and d["industry_exclude"] is None


def test_invalid_missing_explicit_file(tmp_path):
    with pytest.raises(ConfigError, match="找不到設定檔：my.toml"):
        scfg.load(Path("my.toml"))


def test_invalid_toml_syntax(tmp_path):
    with pytest.raises(ConfigError, match="不是合法的 TOML"):
        scfg.load(write(tmp_path, "[report\ntop = 1\n"))


def test_invalid_top_out_of_range(tmp_path):
    with pytest.raises(ConfigError, match=re.escape("report.top 必須是 1～20 的整數：25")):
        scfg.load(write(tmp_path, "[report]\ntop = 25\n"))


@pytest.mark.parametrize("value", ["0", "10.5", "true", '"10"', "-1"])
def test_invalid_top_values(tmp_path, value):
    with pytest.raises(ConfigError, match="report.top 必須是 1～20 的整數"):
        scfg.load(write(tmp_path, f"[report]\ntop = {value}\n"))


def test_top_boundaries():
    assert scfg.parse({"report": {"top": 1}}, None).top == 1
    assert scfg.parse({"report": {"top": 20}}, None).top == 20


def test_invalid_unknown_table(tmp_path):
    with pytest.raises(ConfigError, match="未知的設定「dividend」；可用的表格：report、price"):
        scfg.load(write(tmp_path, "[dividend]\nmin = 3\n"))


def test_invalid_unknown_key(tmp_path):
    with pytest.raises(ConfigError, match="未知的設定「price.low」"):
        scfg.load(write(tmp_path, "[price]\nlow = 3\n"))


def test_invalid_top_level_key(tmp_path):
    with pytest.raises(ConfigError, match="「top」"):
        scfg.load(write(tmp_path, "top = 3\n"))


def test_invalid_price_reversed(tmp_path):
    with pytest.raises(ConfigError, match="price.min 不得大於 price.max：500 > 100"):
        scfg.load(write(tmp_path, "[price]\nmin = 500\nmax = 100\n"))


def test_price_equal_bounds_ok(tmp_path):
    cfg = scfg.load(write(tmp_path, "[price]\nmin = 100\nmax = 100\n"))
    assert cfg.price_min == cfg.price_max == 100.0


@pytest.mark.parametrize("text, name", [
    ("[price]\nmin = true\n", "price.min"),
    ("[price]\nmax = -5\n", "price.max"),
    ("[per]\nmax = 0\n", "per.max"),
    ('[dividend_yield]\nmin = "3"\n', "dividend_yield.min"),
])
def test_invalid_numbers(tmp_path, text, name):
    with pytest.raises(ConfigError, match=re.escape(f"{name} 必須是大於 0 的數字")):
        scfg.load(write(tmp_path, text))


@pytest.mark.parametrize("value", ["nan", "inf", "+inf", "-inf"])
def test_invalid_non_finite(tmp_path, value):
    """TOML 接受 nan、inf；不是「大於 0 的數字」。"""
    for table, key in (("price", "max"), ("per", "max"), ("dividend_yield", "min")):
        with pytest.raises(ConfigError, match=re.escape(f"{table}.{key} 必須是大於 0 的數字")):
            scfg.load(write(tmp_path, f"[{table}]\n{key} = {value}\n"))


@pytest.mark.parametrize("value, text", [(12.345678, "12.345678"), (1234567.0, "1234567"), (100.0, "100"), (0.1, "0.1"), (15, "15"),
                                         (0.00001, "0.00001"), (1e-7, "0.0000001"), (1e20, "100000000000000000000")])
def test_format_full_precision(value, text):
    assert scfg.format_value(value) == text


def test_display_full_precision():
    cfg = scfg.parse({"per": {"max": 12.345678}, "price": {"max": 1234567}}, None)
    assert scfg.display(cfg, "per_max", "倍") == "12.345678 倍" and scfg.display(cfg, "price_max", "元") == "1234567 元"


def test_invalid_industry_unknown_name(tmp_path):
    with pytest.raises(ConfigError, match="「營建業」不是產業別名稱；可用的名稱：水泥工業") as exc:
        scfg.load(write(tmp_path, 'industry.exclude = ["營建業"]\n'))
    assert "建材營造業" in str(exc.value) and "金融保險業" not in str(exc.value).split("可用的名稱：")[1]


def test_invalid_industry_finance(tmp_path):
    with pytest.raises(ConfigError, match="金融保險業不在篩選範圍"):
        scfg.load(write(tmp_path, '[industry]\nonly = ["金融保險業"]\n'))


def test_invalid_industry_both(tmp_path):
    with pytest.raises(ConfigError, match="industry.only 與 industry.exclude 只能擇一"):
        scfg.load(write(tmp_path, '[industry]\nonly = ["半導體業"]\nexclude = ["航運業"]\n'))


@pytest.mark.parametrize("value", ["[]", '"半導體業"', "[1]"])
def test_invalid_industry_list(tmp_path, value):
    with pytest.raises(ConfigError, match="industry.only"):
        scfg.load(write(tmp_path, f"[industry]\nonly = {value}\n"))


def test_invalid_table_not_table(tmp_path):
    with pytest.raises(ConfigError, match="「price」必須是表格"):
        scfg.load(write(tmp_path, "price = 10\n"))


def test_example_loads_as_default():
    cfg = scfg.load(EXAMPLE)
    assert cfg.as_dict() | {"path": None} == ScreenConfig().as_dict()


def test_example_every_item_valid_when_uncommented(tmp_path):
    """範例檔的每一個註解掉的設定取消註解後都能通過檢查（only 與 exclude 擇一，分兩次）。"""
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    setting = re.compile(r"^# ?([a-z_]+ = .+)$")
    for drop in ("only", "exclude"):
        out = []
        for line in lines:
            m = setting.match(line)
            if m and not m.group(1).startswith(drop + " "):
                out.append(m.group(1))
            elif not m:
                out.append(line)
        cfg = scfg.load(write(tmp_path, "\n".join(out) + "\n"))
        assert cfg.has_price and cfg.per_max and cfg.yield_min
        assert (cfg.industry_only is None) == (drop == "only")
