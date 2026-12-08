"""The manager profile figure for the README, drawn from the hand-labelled answers of the test letters.

    python docs/figures/profile_figure.py && node docs/figures/render.mjs docs/figures/html docs/img profile
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from docintel.taxonomy import SIGNALS  # noqa: E402

GROUPS = {"macro": "The market", "positioning": "What they did", "attribution": "Why it made or lost money", "outlook": "What they expect",
          "business": "The business", "document": "The document"}
TONE = {"yes": "flag", "decreased": "flag", "cautious": "flag", "changed": "flag", "elevated": "flag",
        "increased": "plain", "constructive": "good", "neutral": "plain", "no": "plain", "unchanged": "plain", "low": "plain"}
ALERT = {"key_person_event", "liquidity_restriction", "strategy_change", "terms_change", "team_change"}

docs = json.loads((ROOT / "evals/corpus_narrative/signals_truth.json").read_text())["documents"]
letters = {n: d for n, d in docs.items() if d["set"] == "letters" and "Nov2026" in n}
names = [n.split("_")[0] for n in letters]
shown = [s for s in SIGNALS if s.group != "document"]

head = "".join(f"<th>{n}</th>" for n in names)
rows, last = [], None
for s in shown:
    if s.group != last:
        rows.append(f'<tr class="g"><td colspan="{len(names) + 1}">{GROUPS[s.group]}</td></tr>')
        last = s.group
    cells = []
    for d in letters.values():
        ans = d["truth"].get(s.key, [])
        n = d.get("passages", {}).get(s.key)
        if not ans:
            cells.append('<td class="e">·</td>')
            continue
        cls = "alert" if s.key in ALERT and ans[0] in ("yes", "changed") else TONE.get(ans[0], "plain")
        more = f"<sup>{n}</sup>" if n and n > 1 else ""
        cells.append(f'<td><span class="a {cls}">{", ".join(a.replace("_", " ") for a in ans)}</span>{more}</td>')
    rows.append(f"<tr><td class='q'>{s.label}</td>{''.join(cells)}</tr>")

html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
* {{ box-sizing:border-box; margin:0; }} body {{ font-family:Inter,"Helvetica Neue",Arial,sans-serif; color:#16211b; background:transparent; }}
#fig {{ width:1400px; background:#fff; border:1px solid #e2e1da; border-radius:18px; padding:40px 44px 30px; }}
h1 {{ font:650 30px/1.15 Inter; letter-spacing:-.015em; }} .sub {{ font-size:16.5px; color:#55605a; margin-top:8px; max-width:1120px; line-height:1.45; }}
table {{ table-layout:fixed; border-collapse:collapse; width:100%; margin-top:22px; font-size:14px; }}
th {{ text-align:left; font:650 14px Inter; padding:8px 8px; border-bottom:1.5px solid #16211b; }}
td {{ padding:7px 8px; border-bottom:1px solid #eceae3; vertical-align:middle; }}
td.q {{ color:#16211b; font-weight:500; }} td.e {{ color:#c4c8c3; }}
tr.g td {{ font:650 11.5px Inter; letter-spacing:.08em; text-transform:uppercase; color:#194e3b; background:#f3f8ee; padding:7px 8px; border-bottom:0; }}
.a {{ display:inline-block; padding:3px 8px; border-radius:6px; font-size:13px; background:#f2f1ec; color:#2f3a34; }}
.a.flag {{ background:#fdf3d7; color:#7a5a05; }} .a.good {{ background:#e6f5d3; color:#27500f; }} .a.alert {{ background:#b9561a; color:#fff; font-weight:600; }}
sup {{ font:600 10.5px Inter; color:#55605a; margin-left:4px; }}
.key {{ margin-top:16px; font-size:13px; color:#55605a; display:flex; gap:24px; align-items:center; flex-wrap:wrap; }}
</style></head><body><div id="fig">
<h1>Every manager, the same profile.</h1>
<div class="sub">What managers write becomes rows you can filter, count and alert on. Each cell is a narrow question with a fixed list of answers, and each answer opens the passages it rests on. The set of questions is one file and is built to grow from tens of traits to hundreds.</div>
<table><tr><th style="width:210px"></th>{head}</tr>{''.join(rows)}</table>
<div class="key"><span><span class="a alert">yes</span> raises an alert</span><span><span class="a flag">cautious</span> worth a look</span>
<span>· not mentioned in this letter</span><span><sup style="margin:0">2</sup> rests on more than one passage</span>
<span>November 2026 letters from the test set. The managers are invented, so that every right answer is known in advance.</span></div>
</div></body></html>"""
(ROOT / "docs/figures/html/profile.html").write_text(html)
print("wrote profile.html", len(names), "managers", len(shown), "traits")
