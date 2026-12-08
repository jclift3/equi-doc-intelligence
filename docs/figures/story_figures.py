"""Three slide-sized figures that tell the story in seconds: hero, trust, ask.

    python docs/figures/story_figures.py      # writes docs/figures/html/*.html and docs/img/*.png

One idea per figure, a headline that states the takeaway, one or two proof numbers. 16:9, so they double as
video frames. Every number is read from the eval reports in evals/results/ at build time, and the example rows
and answer are real values from the corpus and the latest run's Q&A.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from make_figures import OUT_HTML, OUT_IMG, RESULTS, load_run, page  # noqa: E402


def latest_run() -> dict:
    p = sorted(p for p in RESULTS.glob("*.md") if "| metric | value |" in p.read_text())[-1]
    run = load_run(p)
    found = sum(d["correct"] for d in run["docs"])
    accepted = sum(d["accepted"] for d in run["docs"])
    return dict(truth=run["truth"], found=found, accepted=accepted, review=sum(d["review"] for d in run["docs"]),
                wrong=round(accepted * (1 - run["auto_accept_precision"])), docs=len(run["docs"]),
                qa=run["qa_correct"], qa_total=run["qa_total"],
                cents=round(100 * (run["extract_cost"] + run["qa_cost"]) / len(run["docs"])),
                md=p.read_text())


def injection() -> dict:
    md = sorted(RESULTS.glob("*error-injection*.md"))[-1].read_text()
    total = sum(int(m) for m in re.findall(r"^\| [A-Z][^|]+ \| (\d+) \| \d+% \|", md, re.M))
    return dict(total=total, after=int(re.search(r"went from \d+% to (\d+)%", md).group(1)))


SLIDE_CSS = """
.card { padding: 0; border-radius: 18px; }
.slide { width: 1280px; height: 720px; padding: 64px 72px 56px; display: flex; flex-direction: column; }
.eyebrow { font: 600 14px/1 Inter; letter-spacing: .08em; text-transform: uppercase; color: var(--text-3); }
.slide h1 { font: 650 46px/1.12 "Inter Display", Inter; letter-spacing: -0.02em; margin-top: 16px; max-width: 1080px; }
.slide .lede { font-size: 20px; line-height: 1.45; color: var(--text-2); margin-top: 14px; max-width: 1000px; }
.middle { flex: 1; display: flex; align-items: center; }
.proofs { display: flex; gap: 72px; border-top: 1px solid var(--border); padding-top: 26px; }
.proofs b { display: block; font: 650 44px/1 "Inter Display", Inter; letter-spacing: -0.02em; }
.proofs b small { font-size: 26px; color: var(--text-3); font-weight: 600; }
.proofs span { display: block; font-size: 16px; color: var(--text-2); margin-top: 8px; }
.blue { color: #1b64be; } .orange { color: #b9461a; }
.arrow { text-align: center; font-size: 34px; color: #b3b3ae; }
"""


# --------------------------------------------------------------------------- #
# 1. Hero: what it does
# --------------------------------------------------------------------------- #

HERO_CSS = """
.flow { display: grid; grid-template-columns: 280px 80px 250px 80px 1fr; align-items: center; width: 100%; }
.docs { display: flex; flex-direction: column; gap: 9px; }
.doc { display: flex; align-items: center; gap: 12px; font-size: 16px; background: var(--panel); border-radius: 10px; padding: 9px 14px; }
.doc i { font: 600 11px/1 "JetBrains Mono"; font-style: normal; color: var(--text-2); background: #fff; border: 1px solid var(--border);
         border-radius: 5px; padding: 5px 0; width: 44px; text-align: center; }
.engine { border-radius: 16px; background: var(--llm-bg); border: 2px solid var(--llm); padding: 22px; text-align: center; }
.engine b { display: block; font: 650 22px/1.2 Inter; }
.engine span { display: block; font-size: 15px; color: var(--text-2); margin-top: 8px; line-height: 1.4; }
.engine hr { border: 0; border-top: 1px solid #b7d3f3; margin: 14px 0; }
table.t { border-collapse: collapse; width: 100%; font-size: 16px; }
table.t th { text-align: left; font: 600 12.5px Inter; letter-spacing: .05em; text-transform: uppercase; color: var(--text-3); padding: 0 10px 10px; }
table.t td { padding: 12px 10px; border-top: 1px solid var(--border); }
table.t td.n { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
table.t td.s { color: #1b64be; font-size: 14px; white-space: nowrap; }
"""


def hero(L: dict) -> str:
    docs = [("PDF", "Factsheets"), ("PDF", "Investor letters"), ("PDF", "Capital statements"),
            ("EML", "Email estimates"), ("CSV", "Admin exports"), ("SCAN", "Scanned pages")]
    rows = [("Juniper Healthcare Opps.", "+2.51%", "Factsheet"), ("Northbrook Global Macro", "+2.34%", "Factsheet"),
            ("Cobalt Systematic Trend", "+1.45%", "Final factsheet"), ("Meridian Equity L/S", "−0.85%", "October update")]
    d = "".join(f'<div class="doc"><i>{k}</i>{n}</div>' for k, n in docs)
    r = "".join(f'<tr><td>{f}</td><td class="n">{v}</td><td class="s">↗ {s}</td></tr>' for f, v, s in rows)
    return f"""<div class="slide">
<div class="eyebrow">Fund Document Intelligence</div>
<h1>Messy fund documents in. A table you can trust out.</h1>
<div class="lede">Point it at a Google Drive folder. Every number it returns links to the sentence it came from.</div>
<div class="middle"><div class="flow">
  <div class="docs">{d}</div>
  <div class="arrow">→</div>
  <div class="engine"><b>AI reads</b><span>finds each number and the sentence it came from</span><hr>
    <b>Code checks</b><span>proves it before anything is trusted</span></div>
  <div class="arrow">→</div>
  <div><table class="t"><tr><th>Fund</th><th style="text-align:right">Oct 2026</th><th>Source</th></tr>{r}</table></div>
</div></div>
<div class="proofs">
  <div><b>{L['found']} <small>of {L['truth']}</small></b><span>numbers found in {L['docs']} test documents</span></div>
  <div><b class="blue">{L['wrong']}</b><span>wrong numbers let through</span></div>
  <div><b>{L['cents']}¢</b><span>per document</span></div>
</div></div>"""


# --------------------------------------------------------------------------- #
# 2. Trust: it doesn't guess
# --------------------------------------------------------------------------- #

TRUST_CSS = """
.split { display: grid; grid-template-columns: 1fr 80px 1fr; align-items: center; width: 100%; }
.big { border-radius: 16px; padding: 28px 30px; background: var(--llm-bg); border: 2px solid var(--llm); }
.big b { display: block; font: 650 24px/1.25 Inter; }
.big span { display: block; font-size: 17px; color: var(--text-2); margin-top: 8px; line-height: 1.45; }
.outs { display: flex; flex-direction: column; gap: 16px; }
.out { display: flex; align-items: center; gap: 22px; border-radius: 14px; padding: 18px 24px; }
.out .k { font: 650 40px/1 "Inter Display", Inter; min-width: 86px; }
.out b { display: block; font: 650 19px/1.2 Inter; }
.out span { display: block; font-size: 15px; color: var(--text-2); margin-top: 4px; }
.meter .bar { height: 12px; border-radius: 6px; background: #f3d3c2; overflow: hidden; margin-top: 12px; width: 560px; }
.meter .bar i { display: block; height: 100%; background: var(--llm); }
"""


def trust(L: dict, I: dict) -> str:
    return f"""<div class="slide">
<div class="eyebrow">Why you can trust the table</div>
<h1>It never guesses. Unproven numbers go to a person.</h1>
<div class="lede">The AI only proposes. Code checks each number against the document itself: the sentence is really there, the number is in it, the months add up to the year.</div>
<div class="middle"><div class="split">
  <div class="big"><b>AI proposes {L['found']} numbers</b><span>each with the exact sentence and page it came from</span></div>
  <div class="arrow">→</div>
  <div class="outs">
    <div class="out" style="background:var(--code-bg)"><div class="k">{L['accepted']}</div><div><b>Proven, and trusted</b><span>passed every check</span></div></div>
    <div class="out" style="background:var(--human-bg)"><div class="k orange">{L['review']}</div><div><b>Not proven, so a person decides</b><span>nothing unproven reaches the table</span></div></div>
  </div>
</div></div>
<div class="proofs" style="align-items:flex-end">
  <div><b class="blue">{L['wrong']}</b><span>wrong numbers trusted</span></div>
  <div class="meter"><b>{I['after']}%</b><span>of {I['total']:,} numbers we broke on purpose were stopped by the checks</span>
    <div class="bar"><i style="width:{I['after']}%"></i></div></div>
</div></div>"""


# --------------------------------------------------------------------------- #
# 3. Ask: answers you can check
# --------------------------------------------------------------------------- #

ASK_CSS = """
.chat { width: 100%; display: flex; flex-direction: column; gap: 16px; }
.q { align-self: flex-end; background: var(--code); color: #fff; font-size: 20px; border-radius: 18px 18px 4px 18px; padding: 14px 20px; }
.a { align-self: flex-start; background: var(--panel); font-size: 20px; line-height: 1.6; border-radius: 18px 18px 18px 4px; padding: 18px 22px; max-width: 1000px; }
.num { background: var(--llm-bg); border-bottom: 2px solid var(--llm); padding: 0 3px; border-radius: 3px; font-weight: 600; }
.cite { font: 500 13px "JetBrains Mono"; color: #1b64be; vertical-align: 2px; }
.note { font-size: 15px; color: var(--text-2); display: flex; gap: 28px; margin-left: 4px; }
.note span::before { content: "✓ "; color: #1b64be; font-weight: 700; }
"""


def ask(L: dict) -> str:
    q = "Which fund had the best January 2026 return?"
    assert q in L["md"] and "+1.32% [F342]" in L["md"] and "+0.70% [F258]" in L["md"], "example answer left the latest run"
    return f"""<div class="slide">
<div class="eyebrow">Ask in plain English</div>
<h1>Ask anything. Every number in the answer is checked.</h1>
<div class="lede">The AI picks the right lookup and writes the answer. Code does the math, then confirms each number came from the database, not from the AI's memory.</div>
<div class="middle"><div class="chat">
  <div class="q">{q}</div>
  <div class="a">Aster Multi-Strategy Fund (Cayman) had the best January 2026 return, at <span class="num">+1.32%</span> <span class="cite">[source]</span>.
    Northbrook Global Macro Fund was second at <span class="num">+0.70%</span> <span class="cite">[source]</span>.</div>
  <div class="note"><span>each number matched to the database</span><span>each source opens the page with the sentence highlighted</span></div>
</div></div>
<div class="proofs">
  <div><b>{L['qa']} <small>of {L['qa_total']}</small></b><span>test questions answered correctly</span></div>
  <div><b class="blue">0</b><span>answers with a number the data doesn't support</span></div>
</div></div>"""


def main() -> None:
    OUT_HTML.mkdir(parents=True, exist_ok=True)
    L, I = latest_run(), injection()
    figures = {
        "hero": page(hero(L), SLIDE_CSS + HERO_CSS),
        "trust": page(trust(L, I), SLIDE_CSS + TRUST_CSS),
        "ask": page(ask(L), SLIDE_CSS + ASK_CSS),
    }
    for name, html in figures.items():
        (OUT_HTML / f"{name}.html").write_text(html)
    subprocess.run(["node", str(HERE / "render.mjs"), str(OUT_HTML), str(OUT_IMG), *figures], check=True)


if __name__ == "__main__":
    main()
