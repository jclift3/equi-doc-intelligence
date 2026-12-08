"""Chart for evals/results/20261208-audit.md: every measure from the Dec 8 run of main, with its denominator."""
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
rows = [  # label, numerator, denominator, group
 ("Numbers right (23 docs)", 370, 370, "Accuracy"),
 ("Fund terms right", 61, 61, "Accuracy"),
 ("Comparison statistics right", 131, 131, "Accuracy"),
 ("Ask questions right", 32, 32, "Accuracy"),
 ("Manager-statement answers found", 82, 82, "Accuracy"),
 ("Alerts raised (planted + expected)", 7, 7, "Accuracy"),
 ("Search: right passage ranked first", 25, 36, "Accuracy"),
 ("Planted wrong statements stopped", 366, 386, "Safety net"),
 ("Broken numbers stopped", 1199, 1359, "Safety net"),
 ("Judge agrees with hand labels", 215, 220, "Safety net"),
 ("Month-early date stopped", 96, 178, "Weak spots"),
 ("Wrong share class stopped", 20, 30, "Weak spots"),
 ("Wrong fund in same doc stopped", 8, 11, "Weak spots"),
]
col = {"Accuracy": "#2f6f5e", "Safety net": "#3d6fb6", "Weak spots": "#c0623a"}
fig, ax = plt.subplots(figsize=(10, 6.2), dpi=200)
y = list(range(len(rows)))[::-1]
for yi, (lab, n, d, g) in zip(y, rows):
    ax.barh(yi, 1, color="#ececE8", height=0.62)
    ax.barh(yi, n / d, color=col[g], height=0.62)
    ax.text(1.01, yi, f"{n:,} of {d:,}  ({n/d:.0%})", va="center", fontsize=9, color="#333")
ax.set_yticks(y, [r[0] for r in rows], fontsize=9.5)
ax.set_xlim(0, 1.32); ax.set_xticks([])
for s in ax.spines.values(): s.set_visible(False)
from matplotlib.patches import Patch
ax.legend(handles=[Patch(color=c, label=k) for k, c in col.items()], loc="upper left", bbox_to_anchor=(0, 1.06), ncol=3, frameon=False, fontsize=9)
ax.set_title("Main, Dec 8 2026: real model on the Mac. Every measure with its denominator", loc="left", fontsize=11.5, pad=26)
fig.tight_layout(); fig.savefig(__import__("pathlib").Path(__file__).resolve().parents[1] / "img" / "audit-20261208.png")
