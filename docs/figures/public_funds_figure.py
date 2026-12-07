"""Chart of a public-documents run: python docs/figures/public_funds_figure.py evals/results/<run>-public-funds.md"""
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

src = Path(sys.argv[1]).read_text()
rows = []
for m in re.finditer(r"^\| ([^|]+) \| ([^|]+) \| [^|]+ \| [^|]+ \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) of (\d+) \| (\d+) \| [\d.]+ \|$", src, re.M):
    fund, kind, _pages, vals, acc, held, a_ok, a_all, people = m.groups()
    short = fund.split(" (")[0].replace(" Offshore / Third Point Investors", "").replace(" Limited", "").replace(" Financial Group", "")
    rows.append((f"{short} · {kind.replace('Monthly ', '').replace('SEC Form ', '').split(' (')[0]}", int(vals), int(held), int(a_ok), int(a_all), int(people)))
files = re.findall(r"^\[([^\]]+)\]\(", src, re.M)
for i, f in enumerate(files[:len(rows)]):
    d = re.search(r"(\d{4}-(?:\d{2}|q\d))", f)
    if d:
        rows[i] = (f"{rows[i][0]}, {d.group(1).upper() if 'q' in d.group(1) else d.group(1)}", *rows[i][1:])
head = re.search(r"^(\d+) public documents from (\d+) managers\. (\d+) values extracted, (\d+) accepted.*?(\d+) held.*?(\d+) of (\d+) answers.*?(\d+) statements about people\. Cost \$([\d.]+)", src, re.M | re.S).groups()

ink, green, lime, tan, cream, gold = "#0f2319", "#194e3b", "#dff9ba", "#c9b69a", "#eeece4", "#e0a920"
fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 7.2), dpi=200, facecolor=cream, gridspec_kw={"width_ratios": [1.15, 1]}, sharey=True)
y = range(len(rows))
for ax in (a1, a2):
    ax.set_facecolor(cream)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(left=False, colors=ink)
a1.barh(y, [r[1] for r in rows], color=green, height=0.62)
for i, r in enumerate(rows):
    a1.text(r[1] * 1.08, i, f"{r[1]}" + (f"  ({r[2]} held)" if r[2] else ""), va="center", color=gold if r[2] else ink, fontsize=10,
            fontweight="bold" if r[2] else "normal")
a1.set_xscale("log")
a1.set_xlim(1, 3000)
a1.set_yticks(list(y), [r[0] for r in rows], fontsize=10.5, color=ink)
a1.invert_yaxis()
a1.set_xlabel("numbers extracted (log scale); every one has its quote and page", color=ink)
a1.set_title("Numbers", loc="left", color=ink, fontsize=13)

a2.barh(y, [r[4] for r in rows], color=tan, height=0.62)
a2.barh(y, [r[3] for r in rows], color=lime, height=0.62, edgecolor=green, linewidth=0.6)
for i, r in enumerate(rows):
    a2.text(r[4] + 0.25, i, f"{r[3]} of {r[4]}" + (f"   · {r[5]} {'person' if r[5] == 1 else 'people'}" if r[5] else ""), va="center", color=ink, fontsize=10)
a2.set_xlim(0, 17)
a2.set_xlabel("answers to the set of questions: accepted (lime) of given", color=ink)
a2.set_title("Meaning", loc="left", color=ink, fontsize=13)

docs, mgrs, vals, acc, held, a_ok, a_all, ppl, cost = head
cost = cost.rstrip(".")
fig.suptitle(f"{docs} real public documents from {mgrs} managers, ${cost} to read\n"
             f"{acc} of {vals} numbers passed the checks ({held} held for a person) · {a_ok} of {a_all} answers accepted · {ppl} statements about people",
             x=0.01, ha="left", color=ink, fontsize=13.5, y=0.985, linespacing=1.5)
fig.text(0.01, 0.012, "No answer key exists for real documents: these counts say what passed the checks, not how much of it is right. "
         "A read-through of the accepted answers is in evals/results.", color="#5b6b62", fontsize=9.5)
fig.tight_layout(rect=(0, 0.03, 1, 0.9))
fig.savefig("docs/img/public-funds.png", facecolor=cream)
print("wrote docs/img/public-funds.png", len(rows), "rows")
