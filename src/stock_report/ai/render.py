"""render：檢查 analysis.md，把 AI 段落合併進既有報告。不重新抓取或計算任何資料。"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from stock_report.ai import facts as fx
from stock_report.ai.analysis import KEY_RE, NEWS_REF_RE, SCREEN_SUBS, SECTIONS, Parsed, Result, check, check_screen

AI_MARKER = "<!--AI-SECTIONS-->"
AI_DISCLAIMER = (
    "本報告的分析與建議由 AI 依公開資料產生，僅供研究參考，不保證正確，投資前請自行判斷。"
    "若將含買賣建議的內容公開發佈或提供他人，可能涉及《證券投資信託及顧問法》對投資顧問業務的規範，請自行確認。"
)
SCREEN_DISCLAIMER = (
    "本報告的排序由程式依固定公式計算，理由由 AI 依公開資料產生，僅供研究參考，不保證正確，不構成投資建議，投資前請自行判斷。"
    "若將本報告公開發佈或提供他人，可能涉及《證券投資信託及顧問法》對投資顧問業務的規範，請自行確認。"
)
SCREEN_NAME = re.compile(r"^screen_(?P<date>\d{4}-\d{2}-\d{2})\.html$")
SCREEN_MARKER = "<!--AI-SCREEN:{code}-->"
REPORT_NAME = re.compile(r"^(?P<code>[0-9A-Z]+)_(?P<date>\d{4}-\d{2}-\d{2})\.html$")
META_RE = re.compile(r'<meta name="facts-sha256" content="([0-9a-f]{64})">')
DISCLAIMER_RE = re.compile(r'<p class="disclaimer">.*?</p>', re.S)


class RenderError(Exception):
    """render 無法進行（找不到報告、facts.json 不一致等），結束碼 1。"""


@dataclass
class Rendered:
    report: Path
    output: Path
    facts: dict
    result: Result


def find_report(code: str, reports_dir: Path) -> Path:
    """reports_dir 中該代號、基準日最新的報告（不含 _ai）。"""
    found = sorted(
        (p for p in reports_dir.glob(f"{code}_*.html") if (m := REPORT_NAME.match(p.name)) and m["code"] == code),
        key=lambda p: p.name,
    )
    if not found:
        raise RenderError(f"找不到 {code} 的報告，請先執行 stock-report {code}")
    return found[-1]


def find_screen_report(reports_dir: Path) -> Path:
    """reports_dir 中篩選基準日最新的篩選報告（不含 _ai）。"""
    found = sorted(p for p in reports_dir.glob("screen_*.html") if SCREEN_NAME.match(p.name))
    if not found:
        raise RenderError("找不到篩選報告，請先執行 stock-report screen")
    return found[-1]


def load(
    report: Path, marker: str | None = AI_MARKER, rerun: str | None = None, version: int | None = fx.SCHEMA_VERSION
) -> tuple[str, dict]:
    """讀取報告與同名 facts.json，並核對報告記錄的雜湊。rerun 為重新產生報告的指令，預設依檔名推得；version 為 None 時不檢查版本。"""
    if rerun is None:
        code = REPORT_NAME.match(report.name)["code"] if REPORT_NAME.match(report.name) else "<代號>"
        rerun = f"stock-report {code}"
    if not report.exists():
        raise RenderError(f"找不到報告：{report}")
    facts_path = fx.facts_path(report)
    if not facts_path.exists():
        raise RenderError(f"找不到 {facts_path.name}，請重新執行 {rerun} 產生報告")
    page = report.read_text(encoding="utf-8")
    text = facts_path.read_text(encoding="utf-8")
    meta = META_RE.search(page)
    if not meta or meta.group(1) != fx.sha256(text):
        raise RenderError(f"facts.json 與報告不一致，請重新執行 {rerun}")
    doc = json.loads(text)
    if version is not None and doc.get("schema_version") != version:
        raise RenderError(f"facts.json 版本 {doc.get('schema_version')} 與程式版本 {version} 不符，請重新執行 {rerun}")
    if marker and marker not in page:
        raise RenderError(f"報告缺少 AI 段落插入點，請重新執行 {rerun}")
    return page, doc


def render(report: Path, analysis_text: str, output: Path | None = None) -> Rendered:
    """檢查通過才寫出 _ai.html；未通過時回傳的 result 帶有問題清單，不寫檔。"""
    page, doc = load(report)
    result = check(analysis_text, doc["facts"], doc.get("generated_at"))
    out = output or report.with_name(report.stem + "_ai.html")
    if result.ok:
        merged = page.replace(AI_MARKER, _sections(result.parsed, doc["facts"], doc["base_date"]))
        _write(_replace_disclaimer(merged, AI_DISCLAIMER, "stock-report"), out)
    return Rendered(report, out, doc, result)


def render_screen(report: Path, analysis_text: str, output: Path | None = None) -> Rendered:
    """篩選報告：檢查通過才把 AI 理由插到前 10 名每家公司下方；不寫入建議紀錄。"""
    page, doc = load(report, None, "stock-report screen", version=None)
    if doc.get("code") != fx.SCREEN_CODE:
        raise RenderError(f"{report.name} 不是篩選報告；個股報告請改用 stock-report render <代號>")
    if doc.get("schema_version") != fx.SCREEN_SCHEMA_VERSION:
        raise RenderError(
            f"篩選公式已更新（facts.json 版本 {doc.get('schema_version')}，程式版本 {fx.SCREEN_SCHEMA_VERSION}），請重新執行 stock-report screen"
        )
    top = doc.get("top") or []
    missing = [t["code"] for t in top if SCREEN_MARKER.format(code=t["code"]) not in page]
    if missing:
        raise RenderError(f"報告缺少 {'、'.join(missing)} 的 AI 理由插入點，請重新執行 stock-report screen")
    result = check_screen(analysis_text, doc["facts"], top, doc.get("generated_at"))
    out = output or report.with_name(report.stem + "_ai.html")
    if result.ok:
        merged = page
        for heading, subs in result.parsed.sections.items():
            code = heading.partition(" ")[0]
            merged = merged.replace(SCREEN_MARKER.format(code=code), _screen_reason(result.parsed, subs, doc["facts"], doc["base_date"]))
        _write(_replace_disclaimer(merged, SCREEN_DISCLAIMER, "stock-report screen"), out)
    return Rendered(report, out, doc, result)


def _replace_disclaimer(page: str, text: str, rerun: str) -> str:
    """取代所有免責聲明區塊；必須剛好兩處（開頭與結尾），不依賴兩套 HTML 跳脫結果一致。"""
    merged, count = DISCLAIMER_RE.subn(f'<p class="disclaimer">{html.escape(text)}</p>', page)
    if count != 2:
        raise RenderError(f"報告中的免責聲明應有 2 處，實際找到 {count} 處，請重新執行 {rerun} 產生報告")
    return merged


def _write(text: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")


# ---- 轉成 HTML ----


# 區塊開頭列出其他資料日期時的資料類別；依序比對，取第一個符合者
DATE_GROUPS = [
    (re.compile(r"^fin\.ttm\."), "近 4 季財報"),
    (re.compile(r"^fin\."), "季末財務結構"),
    (re.compile(r"^revenue\."), "月營收"),
    (re.compile(r"^div\."), "股利"),
    (re.compile(r"^peer\.[^.]+\.revenue_yoy$"), "同業月營收"),
    (re.compile(r"^peer\."), "同業財報"),
]


DATE_GROUPS += [
    (re.compile(r"^s\.[^.]+\.(?:roe\w*|gross_margin|operating_margin|opex_\w+|ocf_to_profit|gm_change|fcf|debt_ratio|ni_to_oi)$"), "近 4 季財報"),
    (re.compile(r"^s\.[^.]+\.revenue_3m_yoy$"), "月營收"),
    (re.compile(r"^s\.[^.]+\.p(?:er|br)_pct_10y$"), "近 10 年估值百分位"),
    (re.compile(r"^s\.[^.]+\.(?:per|pbr|per_median|pbr_median|rel_val|rel_val_avg)$"), "本益比與股價淨值比"),
]


def _date_group(key: str) -> str:
    return next((label for pattern, label in DATE_GROUPS if pattern.match(key)), key)


def _as_of(fact: dict) -> str | None:
    return str(fact["date"]) if fact.get("date") else None


def _fact_html(key: str, facts: dict, base_date: str) -> str:
    """數值與單位；不在旁標示日期。資料日期與報告基準日不同者加虛線底線，日期由區塊開頭統一列出，滑鼠提示也有。"""
    fact = facts[key]
    value = html.escape(fx.format_value(fact))
    as_of = _as_of(fact)
    title = f"{key}｜來源：{fact.get('source') or '—'}" + (f"｜資料日期：{as_of}" if as_of else "")
    title = html.escape(title + (f"｜{fact['note']}" if fact.get("note") else ""))
    cls = "fact fact-other-date" if as_of and as_of != base_date else "fact"
    return f'<span class="{cls}" title="{title}">{value}</span>'


def _inline(text: str, facts: dict, base: str) -> str:
    out = html.escape(text)
    out = re.sub(r"\{\{\s*([^{}]+?)\s*\}\}", lambda m: _fact_html(html.unescape(m.group(1)), facts, base), out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return NEWS_REF_RE.sub(lambda m: f'<sup><a href="#news-{m.group(1)}">[{m.group(1)}]</a></sup>', out)


def _block(rows: list[tuple[int, str]], facts: dict, base: str) -> str:
    """只支援段落與「- 」條列。"""
    parts, items, para = [], [], []

    def flush():
        if items:
            parts.append("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>")
            items.clear()
        if para:
            parts.append("<p>" + "<br>".join(para) + "</p>")
            para.clear()

    for _, raw in rows:
        line = raw.strip()
        if not line:
            flush()
        elif line.startswith("- "):
            if para:
                flush()
            items.append(_inline(line[2:], facts, base))
        else:
            if items:
                flush()
            para.append(_inline(line, facts, base))
    flush()
    return "".join(parts)


def other_dates(rows: list[tuple[int, str]], facts: dict, base: str) -> dict[str, list[str]]:
    """區塊引用的數值中，資料日期與報告基準日不同者：{日期: [資料類別, …]}，日期由舊到新，類別依首次出現的順序。"""
    out: dict[str, list[str]] = {}
    for _, text in rows:
        for key in KEY_RE.findall(text):
            as_of = _as_of(facts.get(key, {}))
            if not as_of or as_of == base:
                continue
            labels = out.setdefault(as_of, [])
            if (label := _date_group(key)) not in labels:
                labels.append(label)
    return dict(sorted(out.items()))


def _date_note(base: str, others: dict[str, list[str]], label: str = "報告基準日") -> str:
    text = f"以下數值除另列日期者外，均為{label} {base} 的資料"
    if others:
        listed = "；".join(f"{'、'.join(labels)}為 {day}" for day, labels in others.items())
        text += f"。其他資料日期（數值以虛線底線標示）：{listed}"
    return f'<p class="note">{html.escape(text)}。滑鼠移到數值上可看代號、來源與資料日期。</p>'


def _badge(parsed: Parsed) -> str:
    return (
        f'<p class="ai-badge">AI 生成｜模型：{html.escape(parsed.meta.get("model", ""))}'
        f'｜產生時間：{html.escape(parsed.meta.get("generated_at", ""))}</p>'
    )


def _sections(parsed: Parsed, facts: dict, base: str) -> str:
    out = []
    for name, data_section, title in (("短期分析", "aishort", "AI 短期分析"), ("長期建議", "ailong", "AI 長期建議")):
        insufficient = name == "長期建議" and parsed.long_insufficient
        rows = [] if insufficient else [r for sub_rows in parsed.sections[name].values() for r in sub_rows]
        body = [f'<section data-section="{data_section}">', f"<h2>{title}</h2>", _badge(parsed), _date_note(base, other_dates(rows, facts, base))]
        if insufficient:
            body.append(f"<p>{html.escape(parsed.long_insufficient)}</p>")
        else:
            for sub, rows in parsed.sections[name].items():
                if sub:
                    body.append(f"<h3>{html.escape(sub)}</h3>")
                body.append(_block(rows, facts, base))
        body.append("</section>")
        out.append("\n".join(body))
    news = ['<section data-section="ainews">', f"<h2>{SECTIONS[2]}</h2>", _badge(parsed)]
    news.append('<div class="table-wrap"><table><tr><th>#</th><th>標題</th><th>來源</th><th>日期</th><th>摘要</th></tr>')
    for n in parsed.news:
        news.append(
            f'<tr id="news-{n.number}"><td>[{n.number}]</td>'
            f'<td><a href="{html.escape(n.url)}" rel="noopener noreferrer">{html.escape(n.title)}</a></td>'
            f"<td>{html.escape(n.site)}</td><td>{html.escape(n.date)}</td><td>{html.escape(n.summary)}</td></tr>"
        )
    news.append("</table></div>")
    news.append('<p class="note">新聞由 AI 以網路搜尋取得，內容以各來源為準；與交易所資料不一致時，以報告中的交易所資料為準。</p>')
    news.append("</section>")
    out.append("\n".join(news))
    return "\n".join(out)


def _screen_reason(parsed: Parsed, subs: dict[str, list[tuple[int, str]]], facts: dict, base: str) -> str:
    rows = [r for name in SCREEN_SUBS for r in subs.get(name, [])]
    body = ['<div class="ai-reason">', _badge(parsed), _date_note(base, other_dates(rows, facts, base), "篩選基準日")]
    for name in SCREEN_SUBS:
        body.append(f"<h4>{html.escape(name)}</h4>")
        body.append(_block(subs.get(name, []), facts, base))
    body.append("</div>")
    return "\n".join(body)
