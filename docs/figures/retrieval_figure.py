"""Chart of the retrieval eval: python docs/figures/retrieval_figure.py evals/results/<run>-retrieval.md"""
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

src = Path(sys.argv[1])
rows = {m.group(1): (int(m.group(2)), int(m.group(3)), int(m.group(4)))
        for m in re.finditer(r"^\| (keyword|meaning|hybrid) \| (\d+) \| (\d+) \| (\d+) \|", src.read_text(), re.M)}
names = {"keyword": "Words only", "meaning": "Meaning only", "hybrid": "Both"}
ink, green, lime, tan, cream = "#0f2319", "#194e3b", "#dff9ba", "#c9b69a", "#eeece4"
fig, ax = plt.subplots(figsize=(8, 4.2), dpi=200, facecolor=cream)
ax.set_facecolor(cream)
n = rows["hybrid"][0]
for i, k in enumerate(names):
    _, first, top3 = rows[k]
    ax.barh(i, top3, color=tan if k != "hybrid" else lime, height=0.62)
    ax.barh(i, first, color=green, height=0.62)
    ax.text(first - 0.5, i, f"{first} first", va="center", ha="right", color="white", fontsize=11)
    ax.text(top3 + 0.4, i, f"{top3} in top 3", va="center", color=ink, fontsize=11)
ax.set_yticks(range(3), names.values(), fontsize=12, color=ink)
ax.invert_yaxis()
ax.set_xlim(0, n)
ax.set_xlabel(f"of {n} labelled questions", color=ink)
ax.set_title("Where the right passage ranked", loc="left", color=ink, fontsize=14, pad=12)
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
ax.tick_params(left=False, colors=ink)
fig.tight_layout()
fig.savefig("docs/img/retrieval-eval.png", facecolor=cream)
