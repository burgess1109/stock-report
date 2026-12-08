"""analysis.md 的解析與檢查。規則見 openspec/specs/ai-analysis/spec.md。

check() 一次執行全部檢查並回傳所有問題；沒有問題時才可合併。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

SECTIONS = ("短期分析", "長期建議", "新聞與事件")
SHORT_SUBS = ("方向", "依據", "關鍵價位", "失效條件", "適用期間", "近期事件")
LONG_SUBS = ("方向", "體質評估", "評價位置", "產業方向", "長期風險", "建議", "失效條件", "適用期間")
DIRECTIONS = {"short": ("偏多", "偏空", "盤整觀察"), "long": ("偏多", "中性", "偏空")}
GUARANTEE_WORDS = ("必漲", "必跌", "穩賺", "穩賠", "保證", "一定會", "零風險", "包賺")
LEVEL_WORDS = re.compile(r"支撐|壓力|賣壓|套牢")
METHOD_WORDS = re.compile(r"均線|月線|季線|半年線|年線|週線|前高|前低|成交量集中區間|集中區間|MA\d+")
FORWARD_WORDS = re.compile(r"指引|財測|預估|預期|展望")
INSUFFICIENT = "資料不足，無法評估："

# 營運類關鍵詞：含前瞻用語時豁免（公司財測指引是 facts.json 沒有的內容）
FORWARD_OK_WORDS = {"營收", "毛利率", "營業利益率", "淨利率", "ROE", "ROA", "負債比率"}
# 價位代號：失效條件只能引用這些
PRICE_LEVEL_RE = re.compile(r"^(price\.close|ma\.\d+|high\.\d+|low\.\d+|vp\.\d+\.(?:low|high))$")

# 新聞數字不得取代事實：關鍵詞 → 建議改用的代號
FACT_CATEGORY_WORDS = {
    "營收": "revenue.*",
    "本益比": "val.per*",
    "股價淨值比": "val.pbr*",
    "殖利率": "val.yield*",
    "市值": "peer.<代號>.market_cap",
    "外資": "inst.foreign.* 或 foreign.*",
    "投信": "inst.trust.*",
    "自營商": "inst.dealer.*",
    "三大法人": "inst.total.*",
    "股價": "price.*",
    "收盤": "price.*",
    "均線": "ma.*",
    "KD": "kd.*",
    "MACD": "macd.*",
    "RSI": "rsi.*",
    "融資": "margin.*",
    "融券": "short.ratio",
    "借券": "sbl.*",
    "毛利率": "fin.ttm.gross_margin",
    "營業利益率": "fin.ttm.operating_margin",
    "淨利率": "fin.ttm.net_margin",
    "ROE": "fin.ttm.roe",
    "ROA": "fin.ttm.roa",
    "負債比率": "fin.debt_ratio",
}

KEY_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
NEWS_REF_RE = re.compile(r"\[(\d+)\]")
INVALIDATION_RE = re.compile(r"^-\s*收盤(跌破|站上)\s*\{\{\s*([^{}]+?)\s*\}\}")
PERIOD_RE = {"short": re.compile(r"^(\d+) 個交易日$"), "long": re.compile(r"^(\d+) 個月$")}
NEWS_LINE_RE = re.compile(r"^\[(\d+)\]\s*(.*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# 裸數字檢查前先移除的允許寫法
_ALLOWED_NUMBERS = [
    KEY_RE,
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{4}\s*Q[1-4]"),
    re.compile(r"\d+\s*(?:個交易日|個月|日|週|季|年)"),
    re.compile(r"\d{1,2}\s*月"),  # 月份，例如「11 月營收」
    # 英數名稱（MA20、RSI6、DDR5、HBM3E）；財務指標縮寫接數字（EPS30）或名稱後接單位（XX30 元）不算名稱，視為裸數字
    re.compile(r"(?<![A-Za-z])(?!(?i:EPS|ROE|ROA|PER|PBR)\s*\d)[A-Za-z]+\d+[A-Za-z0-9]*(?!\s*(?:元|%|％|張|倍|億|萬|百分點))"),
    re.compile(r"^\s*\d+\.\s"),
]


@dataclass
class Issue:
    line: int
    message: str

    def __str__(self) -> str:
        return f"第 {self.line} 行：{self.message}" if self.line else self.message


@dataclass
class NewsItem:
    number: int
    title: str
    site: str
    url: str
    date: str
    summary: str
    line: int


@dataclass
class Advice:
    horizon: str  # short / long
    direction: str
    invalidations: list[tuple[str, str]]  # (close_below|close_above, 代號)
    period: tuple[int, str]  # (數量, trading_days|months)
    key_levels: list[str]


@dataclass
class Parsed:
    meta: dict[str, str] = field(default_factory=dict)
    # 段落 → 子段落 → [(行號, 文字)]；新聞與事件直接存行
    sections: dict[str, dict[str, list[tuple[int, str]]]] = field(default_factory=dict)
    long_insufficient: str | None = None
    heading_lines: dict[tuple[str, str], int] = field(default_factory=dict)
    news: list[NewsItem] = field(default_factory=list)
    advice: list[Advice] = field(default_factory=list)


@dataclass
class Result:
    parsed: Parsed
    issues: list[Issue]

    @property
    def ok(self) -> bool:
        return not self.issues


def check(text: str, facts: dict, facts_generated_at: str | None = None) -> Result:
    """facts 為 facts.json 的 facts 物件；facts_generated_at 為該 facts.json 的 generated_at，提供時須與 front matter 一致。"""
    issues: list[Issue] = []
    lines = text.splitlines()
    parsed = Parsed()
    start = _front_matter(lines, parsed, issues)
    given = parsed.meta.get("facts_generated_at")
    if facts_generated_at and given and given != facts_generated_at:
        issues.append(Issue(1, f"analysis.md 依據的 facts.json（facts_generated_at {given}）與目前的 facts.json（{facts_generated_at}）不一致，請依目前的 facts.json 重寫"))
    _structure(lines, start, parsed, issues)
    _keys(lines, start, facts, issues)
    _bare_numbers(parsed, issues)
    _news(parsed, issues)
    _news_numbers(parsed, issues)
    _wording(parsed, issues)
    _advice(parsed, facts, issues)
    issues.sort(key=lambda i: i.line)
    return Result(parsed, issues)


# ---- 解析 ----


def _front_matter(lines: list[str], parsed: Parsed, issues: list[Issue]) -> int:
    """回傳正文起始行的索引。只支援 key: value。"""
    if not lines or lines[0].strip() != "---":
        issues.append(Issue(1, "缺少 front matter（以 --- 開頭，含 model、generated_at、facts_generated_at）"))
        return 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
        key, sep, value = lines[i].partition(":")
        if sep:
            parsed.meta[key.strip()] = value.strip()
    else:
        issues.append(Issue(1, "front matter 沒有結束的 ---"))
        return len(lines)
    for key in ("model", "generated_at", "facts_generated_at"):
        if not parsed.meta.get(key):
            issues.append(Issue(1, f"front matter 缺少 {key}"))
    for key in ("generated_at", "facts_generated_at"):
        if parsed.meta.get(key):
            try:
                datetime.fromisoformat(parsed.meta[key])
            except ValueError:
                issues.append(Issue(1, f"{key} 不是 ISO 8601 時間：{parsed.meta[key]}"))
    return end + 1


def _structure(lines: list[str], start: int, parsed: Parsed, issues: list[Issue]) -> None:
    current = sub = None
    order: list[tuple[str, int]] = []
    subs: dict[str, list[str]] = {}
    for idx in range(start, len(lines)):
        no, raw = idx + 1, lines[idx]
        text = raw.rstrip()
        if text.startswith("## "):
            current, sub = text[3:].strip(), None
            order.append((current, no))
            parsed.sections.setdefault(current, {"": []})
            subs.setdefault(current, [])
            continue
        if text.startswith("### "):
            if current is None:
                issues.append(Issue(no, f"子段落「{text[4:].strip()}」不在任何段落之下"))
                continue
            sub = text[4:].strip()
            subs[current].append(sub)
            parsed.sections[current][sub] = []
            parsed.heading_lines[(current, sub)] = no
            continue
        if current is None:
            if text.strip():
                issues.append(Issue(no, "段落標題之前不應有內容"))
            continue
        parsed.sections[current].setdefault(sub or "", []).append((no, text))

    names = [n for n, _ in order]
    if names != list(SECTIONS):
        issues.append(Issue(order[0][1] if order else 0, f"段落必須依序為：{'、'.join(SECTIONS)}；目前為：{'、'.join(names) or '無'}"))
    expected = {"短期分析": SHORT_SUBS, "長期建議": LONG_SUBS, "新聞與事件": ()}
    line_of = dict(order)
    for name, want in expected.items():
        if name not in parsed.sections:
            continue
        got = subs.get(name, [])
        if name == "長期建議" and not got:
            body = [t for _, t in parsed.sections[name][""] if t.strip()]
            if len(body) == 1 and body[0].strip().startswith(INSUFFICIENT):
                parsed.long_insufficient = body[0].strip()
                continue
        for missing in [s for s in want if s not in got]:
            issues.append(Issue(line_of[name], f"{name}缺少段落：{missing}"))
        for extra in [s for s in got if s not in want]:
            issues.append(Issue(line_of[name], f"{name}有不允許的段落：{extra}"))
        if not [s for s in got if s not in want] and [s for s in want if s in got] != [s for s in got if s in want]:
            issues.append(Issue(line_of[name], f"{name}的段落順序必須為：{'、'.join(want)}"))


def _body(parsed: Parsed, sections: tuple[str, ...] = ("短期分析", "長期建議")) -> list[tuple[int, str]]:
    out = []
    for name in sections:
        for rows in parsed.sections.get(name, {}).values():
            out.extend(rows)
    return sorted(out)


# ---- 檢查 ----


def _keys(lines: list[str], start: int, facts: dict, issues: list[Issue]) -> None:
    for idx in range(start, len(lines)):
        for key in KEY_RE.findall(lines[idx]):
            if key not in facts:
                issues.append(Issue(idx + 1, f"無效代號：{key}"))


def _bare_numbers(parsed: Parsed, issues: list[Issue], sections: tuple[str, ...] = ("短期分析", "長期建議"), news_ok: bool = True) -> None:
    for no, text in _body(parsed, sections):
        if news_ok and NEWS_REF_RE.search(text):
            continue  # 帶新聞引用的行：數字須附來源，另由「新聞數字不得取代事實」檢查
        rest = text
        for pattern in _ALLOWED_NUMBERS:
            rest = pattern.sub(" ", rest)
        if re.search(r"\d", rest):
            issues.append(Issue(no, f"數字必須以代號引用：{text.strip()}"))


def _news(parsed: Parsed, issues: list[Issue]) -> None:
    for no, text in parsed.sections.get("新聞與事件", {}).get("", []):
        if not text.strip():
            continue
        m = NEWS_LINE_RE.match(text.strip())
        if not m:
            issues.append(Issue(no, f"新聞格式錯誤，須為「[n] 標題｜來源網站｜網址｜YYYY-MM-DD｜摘要」：{text.strip()}"))
            continue
        number, fields = int(m.group(1)), [s.strip() for s in m.group(2).split("｜")]
        if not any(s.startswith(("http://", "https://")) for s in fields):
            issues.append(Issue(no, f"新聞 [{number}] 缺少網址"))
            continue
        if len(fields) != 5:
            issues.append(Issue(no, f"新聞 [{number}] 欄位數不符，須為標題｜來源網站｜網址｜日期｜摘要"))
            continue
        title, site, url, day, summary = fields
        if not url.startswith(("http://", "https://")):
            issues.append(Issue(no, f"新聞 [{number}] 網址須以 http:// 或 https:// 開頭"))
        if not DATE_RE.match(day):
            issues.append(Issue(no, f"新聞 [{number}] 日期須為 YYYY-MM-DD：{day}"))
        if not title or not site:
            issues.append(Issue(no, f"新聞 [{number}] 缺少標題或來源網站"))
        if any(n.number == number for n in parsed.news):
            issues.append(Issue(no, f"新聞編號重複：[{number}]"))
            continue
        parsed.news.append(NewsItem(number, title, site, url, day, summary, no))
    known = {n.number for n in parsed.news}
    for no, text in _body(parsed):
        for ref in NEWS_REF_RE.findall(text):
            if int(ref) not in known:
                issues.append(Issue(no, f"引用不存在的新聞：[{ref}]"))


def _news_numbers(parsed: Parsed, issues: list[Issue]) -> None:
    """引用新聞的行：含 facts.json 已有類別的關鍵詞與數字時違規；營運類關鍵詞遇前瞻用語豁免，市場類一律不豁免。"""
    for no, text in _body(parsed):
        if not NEWS_REF_RE.search(text):
            continue
        stripped = KEY_RE.sub(" ", NEWS_REF_RE.sub(" ", text))
        if not re.search(r"\d", stripped):
            continue
        forward = bool(FORWARD_WORDS.search(text))
        for word, key in FACT_CATEGORY_WORDS.items():
            if word in stripped and not (forward and word in FORWARD_OK_WORDS):
                issues.append(Issue(no, f"facts.json 已有此類資料（{word}），請改用代號，例如 {key}：{text.strip()}"))
                break


def _sentences(parsed: Parsed) -> list[tuple[int, str]]:
    out = []
    for no, text in _body(parsed, SECTIONS[:2]):
        for s in re.split(r"[。；！？]", text):
            if s.strip():
                out.append((no, s.strip()))
    return out


def _wording(parsed: Parsed, issues: list[Issue]) -> None:
    for no, s in _sentences(parsed):
        if LEVEL_WORDS.search(s):
            has_level = re.search(r"\{\{\s*(ma|high|low|vp)\.", s)
            if not (has_level and METHOD_WORDS.search(s)):
                issues.append(Issue(no, f"支撐、壓力必須引用價位代號（ma.*、high.*、low.*、vp.*）並寫出方法：{s}"))
        if "目標價" in s and not re.search(r"\{\{\s*val\.", s):
            issues.append(Issue(no, f"目標價只能以情境呈現，並引用估值代號（val.*）說明推算方式：{s}"))
    everything = _body(parsed, SECTIONS)
    for no, text in everything:
        for word in GUARANTEE_WORDS:
            if word in text:
                issues.append(Issue(no, f"禁止的保證性用語：{word}"))


def _content(rows: list[tuple[int, str]]) -> list[tuple[int, str]]:
    return [(no, t.strip()) for no, t in rows if t.strip()]


def _advice(parsed: Parsed, facts: dict, issues: list[Issue]) -> None:
    for horizon, name in (("short", "短期分析"), ("long", "長期建議")):
        sec = parsed.sections.get(name)
        if sec is None or (horizon == "long" and parsed.long_insufficient):
            continue
        label = name[:2]
        direction = _content(sec.get("方向", []))
        dir_value = direction[0][1] if len(direction) == 1 else ""
        if dir_value not in DIRECTIONS[horizon]:
            line = direction[0][0] if direction else parsed.heading_lines.get((name, "方向"), 0)
            issues.append(Issue(line, f"{label}方向只能是{'、'.join(DIRECTIONS[horizon])}其中之一"))

        conds, rows = [], _content(sec.get("失效條件", []))
        if not rows and "失效條件" in sec:
            issues.append(Issue(parsed.heading_lines[(name, "失效條件")], f"{name}缺少失效條件"))
        for no, t in rows:
            m = INVALIDATION_RE.match(t)
            if not m:
                issues.append(Issue(no, f"失效條件須寫成「- 收盤跌破 {{{{代號}}}}」或「- 收盤站上 {{{{代號}}}}」：{t}"))
                continue
            op = "close_below" if m.group(1) == "跌破" else "close_above"
            key = m.group(2)
            if key in facts and not PRICE_LEVEL_RE.match(key):
                issues.append(Issue(no, f"失效條件須引用價位代號（price.close、ma.*、high.*、low.*、vp.*.low／high）：{key}"))
            elif key in facts and facts[key].get("value") is None:
                issues.append(Issue(no, f"失效條件引用的 {key} 沒有數值（{facts[key].get('note') or '缺值'}）"))
            conds.append((op, key))

        period_rows = _content(sec.get("適用期間", []))
        m = PERIOD_RE[horizon].match(period_rows[0][1]) if len(period_rows) == 1 else None
        if not m or int(m.group(1)) <= 0:
            line = period_rows[0][0] if period_rows else parsed.heading_lines.get((name, "適用期間"), 0)
            unit = "N 個交易日" if horizon == "short" else "N 個月"
            issues.append(Issue(line, f"{label}適用期間須寫成「{unit}」，N 為正整數"))
            period = (0, "")
        else:
            period = (int(m.group(1)), "trading_days" if horizon == "short" else "months")

        level_sections = ("關鍵價位",) if horizon == "short" else ("評價位置", "建議")
        levels = [k for s in level_sections for _, t in sec.get(s, []) for k in KEY_RE.findall(t)]
        parsed.advice.append(Advice(horizon, dir_value, conds, period, list(dict.fromkeys(levels))))


# ---- 篩選理由 ----

SCREEN_SUBS = ("理由", "風險")
TRADE_WORDS = ("買進", "賣出", "加碼", "減碼", "目標價", "進場", "出場", "停損", "停利")
UNDERVALUED_WORDS = ("被低估", "低估")
SCREEN_KEY_RE = re.compile(r"^s\.([^.]+)\.")


def check_screen(text: str, facts: dict, top: list[dict], facts_generated_at: str | None = None) -> Result:
    """篩選的 analysis.md：依 top 的順序，每家一個「## 代號 公司簡稱」段落，含「### 理由」「### 風險」。

    規則見 openspec/specs/screen-report/spec.md；數字、無效代號、保證性用語沿用個股 AI 段落的檢查。
    """
    issues: list[Issue] = []
    lines = text.splitlines()
    parsed = Parsed()
    start = _front_matter(lines, parsed, issues)
    given = parsed.meta.get("facts_generated_at")
    if facts_generated_at and given and given != facts_generated_at:
        issues.append(Issue(1, f"analysis.md 依據的 facts.json（facts_generated_at {given}）與目前的 facts.json（{facts_generated_at}）不一致，請依目前的 facts.json 重寫"))
    names = _screen_structure(lines, start, parsed, top, issues)
    _keys(lines, start, facts, issues)
    for heading in names:
        code = heading.partition(" ")[0]
        for no, line in _body(parsed, (heading,)):
            for key in KEY_RE.findall(line):
                m = SCREEN_KEY_RE.match(key)
                if m and m.group(1) != code:
                    issues.append(Issue(no, f"{code} 的段落只能引用 {code} 的代號：{key}"))
        _risk_cites_own_code(parsed, heading, code, issues)
    _bare_numbers(parsed, issues, tuple(names), news_ok=False)
    for no, line in _body(parsed, tuple(names)):
        if NEWS_REF_RE.search(line):
            issues.append(Issue(no, f"篩選理由不查新聞，不得使用引用標記：{line.strip()}"))
        for word in GUARANTEE_WORDS:
            if word in line:
                issues.append(Issue(no, f"禁止的保證性用語：{word}"))
        for word in TRADE_WORDS:
            if word in line:
                issues.append(Issue(no, f"篩選理由不得出現買賣建議用語：{word}：{line.strip()}"))
        word = next((w for w in UNDERVALUED_WORDS if w in line), None)
        if word:
            issues.append(Issue(no, f"篩選理由不得寫「{word}」，請寫出比較對象，例如「本益比低於產業中位數」：{line.strip()}"))
    issues.sort(key=lambda i: i.line)
    return Result(parsed, issues)


def _risk_cites_own_code(parsed: Parsed, heading: str, code: str, issues: list[Issue]) -> None:
    """風險段落至少引用一個該公司的代號；風險等級由程式判斷，AI 在此說明。"""
    sec = parsed.sections.get(heading, {})
    if "風險" in sec and _content(sec["風險"]):
        own = [k for _, t in sec["風險"] for k in KEY_RE.findall(t) if k.startswith(f"s.{code}.")]
        if not own:
            issues.append(Issue(parsed.heading_lines[(heading, "風險")], f"{code} 的風險段落至少要引用一個代號"))


def _screen_structure(lines: list[str], start: int, parsed: Parsed, top: list[dict], issues: list[Issue]) -> list[str]:
    """解析段落並檢查家數、代號、順序、公司簡稱與子段落。回傳段落標題清單（依出現順序）。"""
    current = sub = None
    order: list[tuple[str, int]] = []
    subs: dict[str, list[str]] = {}
    for idx in range(start, len(lines)):
        no, text = idx + 1, lines[idx].rstrip()
        if text.startswith("## "):
            current, sub = text[3:].strip(), None
            order.append((current, no))
            parsed.sections.setdefault(current, {"": []})
            subs.setdefault(current, [])
        elif text.startswith("### "):
            if current is None:
                issues.append(Issue(no, f"子段落「{text[4:].strip()}」不在任何段落之下"))
                continue
            sub = text[4:].strip()
            subs[current].append(sub)
            parsed.sections[current][sub] = []
            parsed.heading_lines[(current, sub)] = no
        elif current is None:
            if text.strip():
                issues.append(Issue(no, "段落標題之前不應有內容"))
        else:
            parsed.sections[current].setdefault(sub or "", []).append((no, text))

    if len(order) != len(top):
        issues.append(Issue(order[0][1] if order else 0, f"段落家數必須與排名相同：應為 {len(top)} 家，目前為 {len(order)} 家"))
    for i, (want, (heading, no)) in enumerate(zip(top, order), 1):
        code, _, name = heading.partition(" ")
        if code != want["code"]:
            issues.append(Issue(no, f"段落順序與排名不符：第 {i} 段應為 {want['code']}"))
        elif name.strip() != want["name"]:
            issues.append(Issue(no, f"{code} 的公司簡稱應為「{want['name']}」，目前為「{name.strip()}」"))
    for heading, no in order:
        code = heading.partition(" ")[0]
        got = subs.get(heading, [])
        for missing in [x for x in SCREEN_SUBS if x not in got]:
            issues.append(Issue(no, f"{code} 缺少段落：{missing}"))
        for extra in [x for x in got if x not in SCREEN_SUBS]:
            issues.append(Issue(no, f"{code} 有不允許的段落：{extra}"))
        if not [x for x in got if x not in SCREEN_SUBS] and [x for x in got if x in SCREEN_SUBS] != [x for x in SCREEN_SUBS if x in got]:
            issues.append(Issue(no, f"{code} 的段落順序必須為：{'、'.join(SCREEN_SUBS)}"))
        for x in SCREEN_SUBS:
            if x in got and not _content(parsed.sections[heading].get(x, [])):
                issues.append(Issue(parsed.heading_lines[(heading, x)], f"{code} 的{x}不得為空"))
        if [t for _, t in parsed.sections[heading].get("", []) if t.strip()]:
            issues.append(Issue(no, f"{code} 的內容必須放在「理由」「風險」段落中"))
    return [h for h, _ in order]
