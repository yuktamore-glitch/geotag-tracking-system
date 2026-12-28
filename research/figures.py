"""Draws the paper's result figures from results.json:  python research/figures.py"""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
R = json.load(open(os.path.join(HERE, "results.json")))
Q = [str(q) for q in R["loss"]]
HONEST = ["honest", "honest_glitchy", "honest_no_speed"]
plt.rcParams.update({"font.family": "Times New Roman", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": "#c2c2c2", "text.color": "#191919", "axes.labelcolor": "#191919"})


def rate(m, kinds, q, x="suspicious"):
    return 100 * sum(R["rates"][m][k][q][x] for k in kinds) / len(kinds)


def save(fig, name):
    fig.savefig(os.path.join(HERE, name), dpi=400, bbox_inches="tight", pad_inches=0.03)


fig, ax = plt.subplots(figsize=(3.4, 2.2))
xs = [100 * float(q) for q in Q]
for m, label, c, mark, style in [("any_warning", "Any warning", "#f47230", "s", "-"), ("average_score", "Average score", "#6a4ce2", "^", "-"),
                                 ("classifier", "Classifier", "#00b894", "D", ":"), ("interval", "Trust interval (ours)", "#257de0", "o", "-")]:
    ax.plot(xs, [rate(m, HONEST, q) for q in Q], color=c, marker=mark, ms=5, lw=1.8, ls=style, label=label)
ax.set(xlabel="Signal loss (% of the day)", ylabel="Honest days accused (%)", ylim=(-3, 104), xticks=xs)
ax.grid(axis="y", color="#e7e7e7", lw=0.6)
ax.legend(frameon=False, fontsize=7, loc="center right", bbox_to_anchor=(1, 0.66))
save(fig, "fig_accused.png")

NAMES = {"honest": "Honest", "honest_glitchy": "Honest, glitchy GPS", "honest_no_speed": "Honest, no speed", "constant_mock": "Constant mock",
         "teleport": "Teleport", "replay": "Replay", "old_photo": "Old photo", "remote_visit": "Remote visit",
         "phone_off": "Phone off", "adaptive_replay": "Adaptive replay"}
fig, ax = plt.subplots(figsize=(3.4, 2.6))
for i, k in enumerate(reversed(NAMES)):
    left = 0
    for x, c, h in [("suspicious", "#dc3c3d", ""), ("unclear", "#fbb315", "////"), ("verified", "#0aac23", "")]:
        w = sum(R["rates"]["interval"][k][q][x] for q in Q) / len(Q) * 100
        ax.barh(i, w, left=left, color=c, height=0.66, edgecolor="white", lw=1, hatch=h, label=x.capitalize() if i == 0 else None)
        if w >= 9:
            ax.text(left + w / 2, i, f"{w:.0f}", ha="center", va="center", fontsize=7, color="white" if x != "unclear" else "#0b0b0b",
                    bbox=dict(boxstyle="round,pad=0.12", fc=c, ec="none"))
        left += w
ax.set(yticks=range(len(NAMES)), yticklabels=list(reversed(NAMES.values())), xlim=(0, 100), xlabel="Days (%), averaged over the four signal-loss levels")
ax.tick_params(axis="y", length=0)
ax.legend(frameon=False, fontsize=7, ncols=3, loc="upper center", bbox_to_anchor=(0.4, 1.13))
save(fig, "fig_verdicts.png")

if __name__ == "__main__":
    for m in ("interval", "no_discount", "any_warning", "any_failed_check", "average_score", "classifier"):
        print(f"{m:17} accused honest {[round(rate(m, HONEST, q), 1) for q in Q]} all {sum(rate(m, HONEST, q) for q in Q) / 4:.2f}",
              f"| phone_off cleared {sum(rate(m, ['phone_off'], q, 'verified') for q in Q) / 4:.1f} adaptive cleared {sum(rate(m, ['adaptive_replay'], q, 'verified') for q in Q) / 4:.1f}",
              f"| five detectable attacks found {sum(rate(m, ['constant_mock', 'teleport', 'replay', 'old_photo', 'remote_visit'], q) for q in Q) / 4:.1f} cleared {sum(rate(m, ['constant_mock', 'teleport', 'replay', 'old_photo', 'remote_visit'], q, 'verified') for q in Q) / 4:.1f}",
              f"| honest unclear {[round(rate(m, HONEST, q, 'unclear'), 1) for q in Q]}")
