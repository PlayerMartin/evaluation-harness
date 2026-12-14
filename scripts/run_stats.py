"""Plot how token counts and turns vary across the trials of one or more pooled runs, with 95% CIs."""

import argparse
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.axes import Axes
from scipy import stats

# Categorical order validated for colour-vision deficiency; assigned per task in fixed order.
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK = "#191919"
INK_SECONDARY = "#666666"
GRID = "#e6e6e6"
METRICS = [
    ("input_tokens", "Input tokens (M)", 1e6, "M"),
    ("uncached_input_tokens", "Uncached input tokens (k)", 1e3, "k"),
    ("output_tokens", "Output tokens (k)", 1e3, "k"),
    ("turns", "Turns", 1.0, ""),
]
CV_METRICS = [
    ("input_tokens", "Input"),
    ("uncached_input_tokens", "Uncached input"),
    ("output_tokens", "Output"),
    ("turns", "Turns"),
]


def mean_ci_cv(values: list[float]) -> tuple[float, float, float]:
    """Mean, 95% CI half-width (Student's t) and coefficient of variation (sample stdev / mean) in %."""
    sample = np.asarray(values, dtype=float)
    mean = float(sample.mean())
    # Equal values have zero spread, for which scipy's t-interval returns nan.
    if len(sample) < 2 or mean == 0 or np.all(sample == sample[0]):
        return mean, 0.0, 0.0
    low, _ = stats.t.interval(0.95, df=len(sample) - 1, loc=mean, scale=stats.sem(sample))
    return mean, mean - float(low), 100 * float(stats.variation(sample, ddof=1))


def load_records(run_dir: Path) -> list[dict]:
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line.strip()]
    for record in records:
        record["uncached_input_tokens"] = record["input_tokens"] - record["cache_read_tokens"]
    return records


def short_task(task: str) -> str:
    parts = task.split("__")[-1].split("-")
    commit = next((part for part in parts if len(part) == 40), "")
    if not commit:
        return task.removeprefix("instance_")[:30]
    return f"{'-'.join(parts[: parts.index(commit)])} {commit[:7]}"


def metric_values(records: list[dict], key: str, scale: float, task: str | None = None) -> list[float]:
    return [r[key] / scale for r in records if task is None or r["task"] == task]


def style_axes(ax: Axes) -> None:
    ax.set_axisbelow(True)
    ax.tick_params(colors=INK_SECONDARY, labelsize=8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color(GRID)
    ax.spines["bottom"].set_color(GRID)


def metric_panel(
    ax: Axes, records: list[dict], tasks: list[str], key: str, title: str, scale: float, unit: str
) -> None:
    rows = [
        (short_task(t), metric_values(records, key, scale, t), COLORS[i % len(COLORS)]) for i, t in enumerate(tasks)
    ]
    rows.append(("All trials", metric_values(records, key, scale), INK))
    xmax = max(max(values) for _, values, _ in rows)
    for y, (_, values, color) in enumerate(rows):
        mean, half, cv = mean_ci_cv(values)
        ax.errorbar(mean, y, xerr=half, fmt="none", ecolor=color, elinewidth=2, capsize=5, capthick=2, zorder=2)
        ax.plot([mean, mean], [y - 0.28, y + 0.28], color=color, linewidth=2, zorder=3)
        # Spread dots vertically so equal values stay visible.
        offsets = [((i % 5) - 2) * 0.07 for i in range(len(values))]
        ax.scatter(
            values,
            [y + offset for offset in offsets],
            s=36,
            color=color,
            alpha=0.75,
            edgecolors="white",
            linewidths=1.2,
            zorder=4,
        )
        label = f"{mean:,.1f} ± {half:,.1f}{unit}\nCV {cv:.0f}%"
        ax.text(0.79, y, label, va="center", fontsize=8, color=INK_SECONDARY, transform=ax.get_yaxis_transform())
    ax.axhline(len(rows) - 1.5, color=GRID, linewidth=1)
    ax.set_yticks(range(len(rows)), [label for label, _, _ in rows], fontsize=9, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, xmax * 1.35)
    ax.set_title(title, loc="left", fontsize=11, color=INK, fontweight="bold")
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    style_axes(ax)
    ax.tick_params(axis="y", length=0, labelsize=9, labelcolor=INK)
    ax.spines["left"].set_visible(False)


def cv_panel(ax: Axes, records: list[dict], tasks: list[str]) -> None:
    width = 0.8 / len(tasks)
    for i, task in enumerate(tasks):
        cvs = []
        for key, _ in CV_METRICS:
            cvs.append(mean_ci_cv(metric_values(records, key, 1.0, task))[2])
        xs = [m + (i - (len(tasks) - 1) / 2) * width for m in range(len(CV_METRICS))]
        color = COLORS[i % len(COLORS)]
        ax.bar(xs, cvs, width=width - 0.02, color=color, label=short_task(task), edgecolor="white", linewidth=1)
    ax.set_xticks(range(len(CV_METRICS)), [label for _, label in CV_METRICS], fontsize=9, color=INK)
    ax.set_title("Within-task CV % (lower = more stable)", loc="left", fontsize=11, color=INK, fontweight="bold")
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    style_axes(ax)
    ax.tick_params(axis="x", labelsize=9, labelcolor=INK)
    ax.legend(fontsize=8, frameon=False, labelcolor=INK_SECONDARY)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "run_dirs", type=Path, nargs="+", help="run directories, pooled, e.g. runs/archive/sanity-glm-20261207-184545"
    )
    run_dirs: list[Path] = parser.parse_args().run_dirs
    records = []
    for run_dir in run_dirs:
        if not (run_dir / "results.jsonl").is_file():
            print(f"{run_dir}: no results.jsonl, not a run directory or no trial has finished yet")
            sys.exit(1)
        records.extend(load_records(run_dir))
    if not records:
        print("no trials recorded")
        sys.exit(1)
    tasks = sorted({r["task"] for r in records})
    reps = max(sum(r["task"] == t for r in records) for t in tasks)
    passed = sum(r["reward"] == 1.0 for r in records)

    fig = plt.figure(figsize=(17, 9), facecolor="white")
    grid = fig.add_gridspec(2, 3)
    metric_axes = [fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1]), fig.add_subplot(grid[0, 2])]
    metric_axes.append(fig.add_subplot(grid[1, 0]))
    for ax, (key, title, scale, unit) in zip(metric_axes, METRICS):
        metric_panel(ax, records, tasks, key, title, scale, unit)
    cv_panel(fig.add_subplot(grid[1, 1:]), records, tasks)

    runs = " + ".join(d.name for d in run_dirs)
    title = f"{runs}: {len(records)} trials, {len(tasks)} tasks × up to {reps} reps, {passed} passed"
    fig.suptitle(title, x=0.01, ha="left", fontsize=14, color=INK, fontweight="bold")
    legend = "Dots = trials · tick = mean · whiskers = 95% CI of the mean (t-distribution) · CV = stdev / mean"
    fig.text(0.01, 0.935, legend, fontsize=9, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    plt.show()


if __name__ == "__main__":
    main()
