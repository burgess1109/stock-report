"""render：檢查 analysis.md，把 AI 段落合併進既有報告。不重新抓取或計算任何資料。"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from stock_report.ai import facts as fx
from stock_report.ai.analysis import NEWS_REF_RE, SECTIONS, Parsed, Result, check

AI_MARKER = "<!--AI-SECTIONS-->"
AI_DISCLAIMER = (
    "本報告的分析與建議由 AI 依公開資料產生，僅供研究參考，不保證正確，投資前請自行判斷。"
    "若將含買賣建議的內容公開發佈或提供他人，可能涉及《證券投資信託及顧問法》對投資顧問業務的規範，請自行確認。"
)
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


def load(report: Path) -> tuple[str, dict]:
    """讀取報告與同名 facts.json，並核對報告記錄的雜湊。"""
    if not report.exists():
        raise RenderError(f"找不到報告：{report}")
    facts_path = fx.facts_path(report)
    if not facts_path.exists():
        raise RenderError(f"找不到 {facts_path.name}，請重新執行 stock-report 產生報告")
    page = report.read_text(encoding="utf-8")
    text = facts_path.read_text(encoding="utf-8")
    meta = META_RE.search(page)
    code = REPORT_NAME.match(report.name)["code"] if REPORT_NAME.match(report.name) else "<代號>"
    if not meta or meta.group(1) != fx.sha256(text):
        raise RenderError(f"facts.json 與報告不一致，請重新執行 stock-report {code}")
    doc = json.loads(text)
    if doc.get("schema_version") != fx.SCHEMA_VERSION:
        raise RenderError(f"facts.json 版本 {doc.get('schema_version')} 與程式版本 {fx.SCHEMA_VERSION} 不符，請重新執行 stock-report {code}")
    if AI_MARKER not in page:
        raise RenderError(f"報告缺少 AI 段落插入點，請重新執行 stock-report {code}")
    return page, doc


def render(report: Path, analysis_text: str, output: Path | None = None) -> Rendered:
    """檢查通過才寫出 _ai.html；未通過時回傳的 result 帶有問題清單，不寫檔。"""
    page, doc = load(report)
    result = check(analysis_text, doc["facts"], doc.get("generated_at"))
    out = output or report.with_name(report.stem + "_ai.html")
    if result.ok:
        merged = page.replace(AI_MARKER, _sections(result.parsed, doc["facts"], doc["base_date"]))
        # 取代所有免責聲明區塊；必須剛好兩處（開頭與結尾），不依賴兩套 HTML 跳脫結果一致
        merged, count = DISCLAIMER_RE.subn(f'<p class="disclaimer">{html.escape(AI_DISCLAIMER)}</p>', merged)
        if count != 2:
            raise RenderError(f"報告中的免責聲明應有 2 處，實際找到 {count} 處，請重新執行 stock-report 產生報告")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(merged, encoding="utf-8")
    return Rendered(report, out, doc, result)


# ---- 轉成 HTML ----


def _fact_html(key: str, facts: dict, base_date: str) -> str:
    """數值與單位；資料日期和報告基準日不同時才在旁標示日期（相同者由區塊開頭統一說明）。"""
    fact = facts[key]
    value = html.escape(fx.format_value(fact))
    as_of = str(fact["date"]) if fact.get("date") else None
    title = f"{key}｜來源：{fact.get('source') or '—'}" + (f"｜資料日期：{as_of}" if as_of else "")
    title = html.escape(title + (f"｜{fact['note']}" if fact.get("note") else ""))
    day = f'<span class="fact-date">（{html.escape(as_of)}）</span>' if as_of and as_of != base_date else ""
    return f'<span class="fact" title="{title}">{value}</span>{day}'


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


def _date_note(base: str) -> str:
    return (
        f'<p class="note">以下數值除另註日期外，均為報告基準日 {html.escape(base)} 的資料；'
        "滑鼠移到數值上可看代號、來源與資料日期。</p>"
    )


def _badge(parsed: Parsed) -> str:
    return (
        f'<p class="ai-badge">AI 生成｜模型：{html.escape(parsed.meta.get("model", ""))}'
        f'｜產生時間：{html.escape(parsed.meta.get("generated_at", ""))}</p>'
    )


def _sections(parsed: Parsed, facts: dict, base: str) -> str:
    out = []
    for name, data_section, title in (("短期分析", "aishort", "AI 短期分析"), ("長期建議", "ailong", "AI 長期建議")):
        body = [f'<section data-section="{data_section}">', f"<h2>{title}</h2>", _badge(parsed), _date_note(base)]
        if name == "長期建議" and parsed.long_insufficient:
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

