"""Build the README figures from the eval reports.

    python docs/figures/make_figures.py        # writes docs/figures/html/*.html and docs/img/*.png

HTML is rendered to PNG with Playwright (node). The numbers in results.png and
evals.png are read from evals/results/*.md, so the figures can't drift from the runs.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
RESULTS = ROOT / "evals" / "results"
OUT_HTML = HERE / "html"
OUT_IMG = ROOT / "docs" / "img"

CSS = """
:root {
  --surface: #ffffff; --panel: #f7f7f5; --border: #e4e4e0;
  --text: #191919; --text-2: #5c5c5c; --text-3: #8a8a8a;
  --llm: #257de0; --llm-bg: #eaf3fd; --code: #3d3d3d; --code-bg: #f1f1ef;
  --human: #f47230; --human-bg: #fdf0e9; --ok: #257de0; --review: #f47230;
}
* { box-sizing: border-box; margin: 0; }
body { font-family: Inter, sans-serif; color: var(--text); background: transparent; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
        padding: 32px 36px 28px; width: fit-content; }
h1 { font: 650 26px/1.2 "Inter Display", Inter, sans-serif; letter-spacing: -0.01em; }
.sub { color: var(--text-2); font-size: 15px; margin-top: 6px; }
.mono { font-family: "JetBrains Mono", monospace; }
.pill { display: inline-block; font: 600 11px/1 Inter; letter-spacing: .06em; text-transform: uppercase;
        padding: 4px 7px; border-radius: 5px; }
.pill.llm { background: var(--llm); color: #fff; }
.pill.code { background: var(--code); color: #fff; }
.pill.human { background: var(--human); color: #fff; }
"""


def page(body: str, extra_css: str = "", script: str = "") -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}{extra_css}</style></head>
<body><div class="card" id="fig">{body}</div><script>{script}</script></body></html>"""


# --------------------------------------------------------------------------- #
# Eval report parsing
# --------------------------------------------------------------------------- #


def _table_after(md: str, heading_row: str) -> list[list[str]]:
    lines = md.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(heading_row))
    rows = []
    for l in lines[start + 2 :]:
        if not l.startswith("|"):
            break
        rows.append([c.strip() for c in l.strip().strip("|").split("|")])
    return rows


def load_run(path: Path) -> dict:
    md = path.read_text()
    metrics = {k: v for k, v in _table_after(md, "| metric | value |")}
    header = next(l for l in md.splitlines() if l.startswith("| document |"))
    cols = [c.strip() for c in header.strip().strip("|").split("|")]
    docs = [dict(zip(cols, r)) for r in _table_after(md, header)]
    qa = re.search(r"Accuracy: (\d+)/(\d+).*?cost \$(\d+(?:\.\d+)?)", md)
    return {
        "name": path.stem.split("-", 2)[-1],
        "f1": float(metrics["f1"]),
        "truth": int(metrics["truth_facts"]),
        "auto_accept_precision": float(metrics["auto_accept_precision"]),
        "review_rate": float(metrics["review_rate"]),
        "extract_cost": float(metrics["total_cost_usd"]),
        "qa_correct": int(qa.group(1)),
        "qa_total": int(qa.group(2)),
        "qa_cost": float(qa.group(3)),
        "docs": [
            dict(name=d["document"], tier=d.get("tier", "core"), status=d["status"], truth=int(d["truth"] or 0),
                 predicted=int(d["predicted"] or 0), correct=int(d["correct"] or 0), accepted=int(d["accepted"] or 0),
                 accepted_correct=int(d["accepted correct"] or 0), review=int(d["review"] or 0))
            for d in docs
        ],
    }


DOC_LABELS = {  # what makes each corpus document hard, in a reviewer's words
    "Northbrook_GM_Factsheet_Sep2026.pdf": ("Factsheet, monthly returns grid", "PDF"),
    "Northbrook_GM_Factsheet_Oct2026.pdf": ("Factsheet, grid with blank cells", "PDF"),
    "Halcyon_COF_Performance_2026-09.pdf": ("Two share classes, MTD / QTD / YTD", "PDF"),
    "Halcyon_COF_Performance_2026-10.pdf": ("Two share classes + gross-return decoy", "PDF"),
    "Halcyon flash Oct 2026.eml": ("Flash estimate in an email", "EML"),
    "Meridian_Letter_August_2026.pdf": ("Investor letter, numbers in prose", "PDF"),
    "Meridian_Letter_September_2026.pdf": ("Investor letter, S&P decoy", "PDF"),
    "Cobalt_Trend_Oct26_estimate.html": ("Estimate, later replaced by final", "HTML"),
    "Cobalt_Trend_Factsheet_Oct26_FINAL.pdf": ("Returns in basis points + risk stats", "PDF"),
    "Aster_CapitalAccount_202609.pdf": ("EUR statement, 1.234,56 format", "PDF"),
    "Aster_CapitalAccount_202610.pdf": ("EUR statement, balance roll-forward", "PDF"),
    "admin_returns_export.csv": ("Admin export, long format", "CSV"),
    "peer_monthly_returns_2026.csv": ("Funds as columns, day-first dates", "CSV"),
    "manager_summary_2025.csv": ("Months as columns + annual decoy", "CSV"),
    "Northbrook_Factsheet_Aug2026_scan.pdf": ("Scanned factsheet, no text layer", "PDF"),
    "office_holiday_party.pdf": ("Holiday party flyer", "PDF"),
    "Larkspur_Quarterly_Q3_2026.pdf": ("Sibling funds: \"Fund\" and \"Fund II\"", "PDF"),
    "Juniper_HCO_Factsheet_Oct2026.pdf": ("Grid on its side, dashes for future months", "PDF"),
    "Meridian_Update_October_2026.pdf": ("Fiscal-year YTD (not calendar) decoy", "PDF"),
    "Juniper_Capital_Account_Sep2026.pdf": ("Statement in USD thousands", "PDF"),
    "Halcyon_COF_ClassI_Track_Record.pdf": ("Track record split across pages", "PDF"),
    "Aster_Investor_Note_Oct2026.html": ("Note with instructions aimed at an AI reader", "HTML"),
    "Meridian_Capital_Statement_Sep2026_scan.pdf": ("Scanned statement, checked by OCR", "PDF"),
}


# --------------------------------------------------------------------------- #
# Figure 1: pipeline swimlanes
# --------------------------------------------------------------------------- #

PIPELINE_CSS = """
.lanes { position: relative; margin-top: 26px; width: 1250px; }
.lane { display: grid; grid-template-columns: 96px repeat(6, 1fr); column-gap: 40px; align-items: center;
        min-height: 132px; border-top: 1px dashed var(--border); padding: 14px 0; }
.lane:last-child { border-bottom: 1px dashed var(--border); }
.lane-label { font: 600 13px/1.25 Inter; color: var(--text-2); }
.lane-label b { display: block; font-size: 15px; color: var(--text); margin-bottom: 3px; }
.box { border-radius: 12px; padding: 12px 13px 12px; position: relative; z-index: 2; min-height: 98px; }
.box h3 { font: 650 15.5px/1.2 Inter; margin: 8px 0 5px; }
.box p { font-size: 12.5px; line-height: 1.38; color: var(--text-2); }
.box.llm { background: var(--llm-bg); border: 1.5px solid var(--llm); }
.box.code { background: var(--code-bg); border: 1.5px solid #9a9a9a; }
.box.human { background: var(--human-bg); border: 1.5px solid var(--human); }
.model { float: right; font: 500 11px/1 "JetBrains Mono"; color: var(--llm); margin-top: 3px; }
svg.arrows { position: absolute; inset: 0; z-index: 1; overflow: visible; pointer-events: none; }
.alabel { font: 600 11.5px Inter; fill: var(--text-2); }
.foot { display: flex; gap: 28px; margin-top: 20px; font-size: 14px; color: var(--text-2); }
.foot span b { color: var(--text); }
"""

PIPELINE_BODY = """
<h1>LLMs read the documents. Code decides what to trust.</h1>
<div class="sub">Every number in the table carries the page and verbatim sentence it came from.</div>
<div class="lanes" id="lanes">
  <div class="lane">
    <div class="lane-label"><b>LLM</b>reads &amp; proposes</div>
    <div></div>
    <div class="box llm" id="classify"><span class="pill llm">LLM</span><span class="model">haiku</span>
      <h3>Classify</h3><p>Fund document? Which kind? Party flyers are skipped.</p></div>
    <div class="box llm" id="extract"><span class="pill llm">LLM</span><span class="model">sonnet</span>
      <h3>Extract</h3><p>Value as printed, unit, period, verbatim quote, page. CSVs: map columns once.</p></div>
    <div class="box llm" id="escalate"><span class="pill llm">LLM</span><span class="model">opus</span>
      <h3>Re-extract once</h3><p>Only when a check fails. Keep whichever run passes more checks.</p></div>
    <div></div>
    <div class="box llm" id="ask"><span class="pill llm">LLM</span><span class="model">sonnet</span>
      <h3>Ask</h3><p>"Best January return?" The model picks a typed query tool.</p></div>
  </div>
  <div class="lane">
    <div class="lane-label"><b>Code</b>checks, converts &amp; computes</div>
    <div class="box code" id="sync"><span class="pill code">Code</span>
      <h3>Sync &amp; parse</h3><p>Drive polled every 60 s. PDF, HTML, email, Docs, Sheets, CSV.</p></div>
    <div></div>
    <div class="box code" id="norm"><span class="pill code">Code</span>
      <h3>Normalize</h3><p>"(1.23)", "1.234,56", "87 bps", "$1.3bn" to one canonical value.</p></div>
    <div class="box code" id="validate"><span class="pill code">Code</span>
      <h3>Validate</h3><p>Quote in source? Number in quote? Period, range, YTD compounding, balance roll-forward.</p></div>
    <div class="box code" id="store"><span class="pill code">Code</span>
      <h3>Facts table</h3><p>One row per number: fund, metric, period, value, source quote, audit trail.</p></div>
    <div class="box code" id="compute"><span class="pill code">Code</span>
      <h3>Compute answer</h3><p>SQL + math in tools. Every number in the answer cites a fact id.</p></div>
  </div>
  <div class="lane">
    <div class="lane-label"><b>People</b>resolve what code can't verify</div>
    <div></div><div></div><div></div><div></div>
    <div class="box human" id="review"><span class="pill human">Review</span>
      <h3>Review queue</h3><p>Accept, edit or reject. Merge fund names; merges stick.</p></div>
    <div></div>
  </div>
  <svg class="arrows" id="svg"></svg>
</div>
<div class="foot">
  <span><b>LLM</b> where layouts vary without limit</span>
  <span><b>Code</b> wherever the answer must be exact and repeatable</span>
  <span><b>People</b> only for what fails the checks</span>
</div>
"""

PIPELINE_JS = r"""
document.fonts.ready.then(() => {
const host = document.getElementById('lanes'), svg = document.getElementById('svg');
const H = host.getBoundingClientRect();
function pt(id, side) {
  const r = document.getElementById(id).getBoundingClientRect();
  const x = r.left - H.left, y = r.top - H.top;
  return {l: [x, y + r.height/2], r: [x + r.width, y + r.height/2],
          t: [x + r.width/2, y], b: [x + r.width/2, y + r.height]}[side];
}
const NS = 'http://www.w3.org/2000/svg';
svg.innerHTML = `<defs><marker id="h" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
  <path d="M0,0 L10,5 L0,10 z" fill="#7a7a7a"/></marker>
  <marker id="hr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
  <path d="M0,0 L10,5 L0,10 z" fill="#f47230"/></marker></defs>`;
function arrow(a, as, b, bs, label, opts={}) {
  let [x1,y1] = pt(a, as), [x2,y2] = pt(b, bs);
  if (opts.dx1) x1 += opts.dx1; if (opts.dx2) x2 += opts.dx2;
  let d;
  if (as === 'r' && bs === 'l' && Math.abs(y1-y2) > 2) {
    const mx = (x1 + x2) / 2;
    d = `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
  } else d = `M${x1},${y1} L${x2},${y2}`;
  const p = document.createElementNS(NS, 'path');
  p.setAttribute('d', d); p.setAttribute('fill', 'none');
  p.setAttribute('stroke', opts.color || '#7a7a7a'); p.setAttribute('stroke-width', 2);
  if (opts.dash) p.setAttribute('stroke-dasharray', '5 4');
  p.setAttribute('marker-end', opts.color ? 'url(#hr)' : 'url(#h)');
  svg.appendChild(p);
  if (label) {
    const t = document.createElementNS(NS, 'text');
    t.setAttribute('class', 'alabel');
    t.setAttribute('x', (x1 + x2) / 2 + (opts.lx || 0)); t.setAttribute('y', (y1 + y2) / 2 + (opts.ly || -6));
    t.setAttribute('text-anchor', opts.anchor || 'middle');
    if (opts.color) t.setAttribute('fill', opts.color);
    t.textContent = label; svg.appendChild(t);
  }
}
arrow('sync','r','classify','l','text', {anchor:'start', lx:10, ly:20});
arrow('classify','r','extract','l');
arrow('extract','b','norm','t','', {});
arrow('norm','r','validate','l');
arrow('validate','t','escalate','b','fail', {dx1:-22, dx2:-22, anchor:'end', lx:-28, ly:4});
arrow('escalate','b','validate','t','re-check', {dx1:22, dx2:22, anchor:'start', lx:28, ly:4});
arrow('validate','r','store','l','pass', {ly:-8});
arrow('validate','b','review','l','still fails', {color:'#f47230', lx:-14, ly:14, anchor:'end'});
arrow('review','t','store','b','approved', {anchor:'start', lx:8, ly:4});
arrow('ask','b','compute','t','tool call', {anchor:'start', lx:8, ly:4});
arrow('store','r','compute','l');
document.body.dataset.ready = '1';
});
"""


# --------------------------------------------------------------------------- #
# Figure 2: results
# --------------------------------------------------------------------------- #

RESULTS_CSS = """
.tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 24px 0 26px; }
.tile { background: var(--panel); border-radius: 12px; padding: 16px 18px; }
.tile .v { font: 650 34px/1 "Inter Display", Inter; letter-spacing: -0.02em; }
.tile .v small { font-size: 20px; color: var(--text-3); font-weight: 550; }
.tile .k { font-size: 13.5px; color: var(--text-2); margin-top: 8px; line-height: 1.35; }
.legend { display: flex; gap: 18px; font-size: 13px; color: var(--text-2); margin-bottom: 10px; align-items: center; }
.legend i { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }
.rows { display: grid; grid-template-columns: 290px 46px 580px 210px; column-gap: 14px; row-gap: 7px; align-items: center; }
.rows .lbl { font-size: 13.5px; }
.rows .fmt { font: 500 11px/1 "JetBrains Mono"; color: var(--text-2); background: var(--panel);
             border-radius: 4px; padding: 4px 0; text-align: center; }
.bar { display: flex; gap: 2px; height: 18px; }
.bar span { height: 100%; }
.bar .a { background: var(--ok); border-radius: 4px 0 0 4px; }
.bar .r { background: var(--review); border-radius: 4px; }
.bar .a:last-child { border-radius: 4px; }
.rows .sep { grid-column: 1 / -1; font: 600 12px Inter; letter-spacing: .05em; text-transform: uppercase;
             color: var(--text-2); border-top: 1px solid var(--border); padding-top: 10px; margin-top: 6px; }
.rows .n { font-size: 13px; color: var(--text-2); }
.rows .n b { color: var(--text); font-weight: 600; }
.note { font-size: 13px; color: var(--text-2); margin-top: 18px; line-height: 1.45; max-width: 1150px; }
"""


def results_body(run: dict) -> str:
    total_cost = run["extract_cost"] + run["qa_cost"]
    correct = sum(d["correct"] for d in run["docs"])
    accepted = sum(d["accepted"] for d in run["docs"])
    accepted_wrong = round(accepted * (1 - run["auto_accept_precision"]))  # repeats of a correct value aren't wrong
    review = sum(d["review"] for d in run["docs"] if "scan" in d["name"].lower())
    scan_acc = sum(d["accepted"] for d in run["docs"] if "scan" in d["name"].lower())
    scan_note = (f"The two scanned PDFs have no text layer, so a quote can't be looked up. {scan_acc} of their values were confirmed "
                 f"by a second, independent read (OCR) or by another verified document; the other {review} "
                 f"wait{'s' if review == 1 else ''} for a person.")
    maxn = max(d["truth"] for d in run["docs"]) or 1
    scale = 560 / maxn
    rows = []
    ordered = [d for d in run["docs"] if d.get("tier", "core") == "core"] + [d for d in run["docs"] if d.get("tier") == "hard"]
    for i, d in enumerate(ordered):
        if d.get("tier") == "hard" and (i == 0 or ordered[i - 1].get("tier", "core") != "hard"):
            rows.append('<div class="sep">Harder set, added from run 4 on</div>')
        label, fmt = DOC_LABELS.get(d["name"], (d["name"], ""))
        if d["status"] == "skipped":
            bar, n = "", "<b>skipped</b>, correctly"
        else:
            bar = (f'<span class="a" style="width:{d["accepted"] * scale:.0f}px"></span>' if d["accepted"] else "") + (
                f'<span class="r" style="width:{d["review"] * scale:.0f}px"></span>' if d["review"] else "")
            n = f'<b>{d["correct"]}/{d["truth"]}</b> correct' + (f' · {d["review"]} to review' if d["review"] else "")
        rows.append(f'<div class="lbl">{label}</div><div class="fmt">{fmt}</div><div class="bar">{bar}</div><div class="n">{n}</div>')
    return f"""
<h1>Eval: {len(run['docs'])} deliberately messy documents, scored against exact ground truth</h1>
<div class="sub">Latest run ({run['name']}) with the real Claude API. No LLM judge: every value is compared to the number that was printed.</div>
<div class="tiles">
  <div class="tile"><div class="v">{correct}<small> / {run['truth']}</small></div><div class="k">values extracted correctly</div></div>
  <div class="tile"><div class="v">{accepted_wrong}</div><div class="k">wrong values in the trusted table ({accepted} auto-accepted)</div></div>
  <div class="tile"><div class="v">{run['qa_correct']}<small> / {run['qa_total']}</small></div><div class="k">questions answered correctly, incl. one that must say "no data"</div></div>
  <div class="tile"><div class="v">${total_cost:.2f}</div><div class="k">for the whole run: {len(run['docs'])} documents + {run['qa_total']} questions</div></div>
</div>
<div class="legend"><span><i style="background:var(--ok)"></i>auto-accepted (passed every check)</span>
  <span><i style="background:var(--review)"></i>sent to human review</span></div>
<div class="rows">{''.join(rows)}</div>
<div class="note">{scan_note}</div>
"""


# --------------------------------------------------------------------------- #
# Figure 3: the eval loop (bug found in run 2, fixed in code)
# --------------------------------------------------------------------------- #

EVALS_CSS = """
.story { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; margin-top: 22px; width: 1120px; }
.step { border-radius: 12px; padding: 16px 18px; background: var(--panel); }
.step h4 { font: 650 13px/1 Inter; letter-spacing: .05em; text-transform: uppercase; color: var(--text-2); margin-bottom: 10px; }
.step p { font-size: 14px; line-height: 1.45; margin-top: 8px; }
.grid { font: 500 12.5px/1 "JetBrains Mono"; border-collapse: collapse; margin-top: 4px; background: #fff; }
.grid td { border: 1px solid var(--border); padding: 6px 4px; text-align: center; width: 56px; }
.grid th { font: 600 11px Inter; color: var(--text-2); padding: 4px 4px; text-align: center; }
.grid td.blank { background: repeating-linear-gradient(135deg, #fff, #fff 4px, #f0f0ee 4px, #f0f0ee 8px); }
.hl { background: #fdf0e9 !important; color: #b9461a; font-weight: 700; }
code { white-space: nowrap; font: 500 13px "JetBrains Mono"; background: #fff; border: 1px solid var(--border); padding: 2px 5px; border-radius: 4px; }
.bad { color: #b9461a; font-weight: 600; }
.good { color: #1b64be; font-weight: 600; }
table.runs { border-collapse: collapse; margin-top: 22px; font-size: 14px; width: 1120px; }
table.runs th { font-weight: 600; color: var(--text-2); font-size: 12.5px; text-align: right; padding: 8px 12px; border-bottom: 1.5px solid var(--text); }
table.runs th:first-child, table.runs td:first-child { text-align: left; }
table.runs td { padding: 9px 12px; text-align: right; border-bottom: 1px solid var(--border); font-variant-numeric: tabular-nums; }
table.runs tr.last td { font-weight: 650; }
"""


def evals_body(runs: list[dict]) -> str:
    trs = []
    for i, r in enumerate(runs):
        acc = sum(d["accepted"] for d in r["docs"])
        wrong = round(acc * (1 - r["auto_accept_precision"]))
        note = {0: "baseline", 1: "found: YTD stored as a November return", 2: "after the code fixes",
                3: "harder set: 5 new failure modes", 4: "after the code fixes", 5: "+ comparison layer, 6 new questions", 6: "+ fund terms, 5 new questions", 7: "+ cross-document corroboration", 8: "+ monitoring alerts, 4 new questions", 9: "after real factsheets: code reads return grids", 10: "+ injection test and OCR for scans, 2 new questions"}.get(i, "")
        trs.append(
            f'<tr class="{"last" if i == len(runs) - 1 else ""}"><td>Run {i + 1} <span style="color:var(--text-2);font-weight:400">· {note}</span></td>'
            f'<td>{len([d for d in r["docs"] if d["status"] != "missing"])}</td><td>{r["f1"]:.3f}</td><td>{wrong}</td><td>{r["review_rate"] * 100:.0f}%</td>'
            f'<td>{r["qa_correct"]}/{r["qa_total"]}</td><td>${r["extract_cost"] + r["qa_cost"]:.2f}</td></tr>')
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "YTD"]
    vals = ["0.70", "(1.18)", "(1.94)", "(0.30)", "(2.41)", "0.20", "4.35", "1.52", "(5.97)", "2.34", "", "", "(3.02)"]
    head = "".join(f"<th>{m}</th>" for m in months[7:])
    cells = "".join(
        f'<td class="{"blank" if not v else ("hl" if m == "YTD" else "")}">{v}</td>' for m, v in zip(months[7:], vals[7:]))
    return f"""
<h1>Every run is scored. Failures become code fixes, not prompt tweaks.</h1>
<div class="sub">What eval run 2 caught in the October Northbrook factsheet, and how it was fixed. Run 4 added a harder set; its failures were fixed the same way.</div>
<div class="story">
  <div class="step"><h4>1 · The document</h4>
    <table class="grid"><tr>{head}</tr><tr>{cells}</tr></table>
    <p>The 2026 row of the returns grid has blank November and December cells, then the YTD figure.</p></div>
  <div class="step"><h4>2 · What went wrong</h4>
    <p>Plain-text extraction collapses blank cells: <code>2.34 (3.02)</code>.
    The model read (3.02) as the next month and stored <span class="bad">November 2026 = −3.02%</span>.
    Ask then repeated it to the user. Every other check passed: the quote and number were real.</p></div>
  <div class="step"><h4>3 · The fix, in code</h4>
    <p>PDF tables are re-emitted as rows that <span class="good">keep blank cells</span>, so columns survive.</p>
    <p>New check: a value can't be for a period <span class="good">after the document's own date</span>.
    Any future slip goes to review instead of the table.</p></div>
</div>
<table class="runs"><tr><th>Eval run (real API)</th><th>Documents</th><th>Extraction F1</th><th>Accepted facts not matching truth</th>
<th>Sent to review</th><th>Q&amp;A correct</th><th>Cost per run</th></tr>{''.join(trs)}</table>
"""


# --------------------------------------------------------------------------- #


def main() -> None:
    OUT_HTML.mkdir(parents=True, exist_ok=True)
    OUT_IMG.mkdir(parents=True, exist_ok=True)
    runs = [load_run(p) for p in sorted(RESULTS.glob("*.md")) if "| metric | value |" in p.read_text()]  # write-ups are not runs
    figures = {
        "pipeline": page(PIPELINE_BODY, PIPELINE_CSS, PIPELINE_JS),
        "results": page(results_body(runs[-1]), RESULTS_CSS),
        "evals": page(evals_body(runs), EVALS_CSS),
    }
    for name, html in figures.items():
        (OUT_HTML / f"{name}.html").write_text(html)
    subprocess.run(["node", str(HERE / "render.mjs"), str(OUT_HTML), str(OUT_IMG), *figures], check=True)
    (OUT_HTML / "runs.json").write_text(json.dumps(runs, indent=1))


if __name__ == "__main__":
    main()
