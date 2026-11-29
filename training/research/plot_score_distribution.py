"""图 2：已知 / 未知样本的“未知度”分布（审稿动机图）

读取 open_set_eval.py 产出的 scores.csv（逐框打分），按 source=known / unknown 分组，
对每个打分器画归一化直方图，并输出均值/中位数/AUROC 到 score_separation_*.csv。

用法：
  python training/research/plot_score_distribution.py --scores research_out/eval/S1_s42/scores.csv \
      --out-dir research_out/figures --title "S1（留出 Leaf rust）已知与未知的未知度分布"
  python training/research/plot_score_distribution.py --pattern "research_out/eval/S1_s*\scores.csv" \
      --out-dir research_out/figures
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# 中文字体（Windows 自带雅黑），避免标题出现方块
for _name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"):
    if any(_name == f.name for f in matplotlib.font_manager.fontManager.ttflist):
        plt.rcParams["font.sans-serif"] = [_name]
        break
plt.rcParams["axes.unicode_minus"] = False

SCORERS = ("msp", "entropy", "energy", "mahalanobis", "proto", "fusion")
LABELS = {
    "msp": "MSP",
    "entropy": "Entropy",
    "energy": "Energy",
    "mahalanobis": "Mahalanobis",
    "proto": "Prototype",
    "fusion": "Fusion",
}
C_KNOWN = "#4C78A8"
C_UNKNOWN = "#E45756"


def load_scores(paths: list[Path]) -> dict[str, dict[str, np.ndarray]]:
    """返回 {scorer: {'known': 1d array, 'unknown': 1d array}}"""
    rows = {s: {"known": [], "unknown": []} for s in SCORERS}
    for path in paths:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                src = (row.get("source") or "").strip()
                if src not in ("known", "unknown"):
                    continue
                for s in SCORERS:
                    raw = row.get(s)
                    if raw in (None, ""):
                        continue
                    try:
                        rows[s][src].append(float(raw))
                    except ValueError:
                        continue
    return {s: {k: np.asarray(v, dtype=float) for k, v in d.items()} for s, d in rows.items()}


def auroc(pos: np.ndarray, neg: np.ndarray) -> float:
    """AUROC：未知（pos）分数高于已知（neg）的概率，用秩和公式，不依赖 sklearn。"""
    if pos.size == 0 or neg.size == 0:
        return float("nan")
    allv = np.concatenate([pos, neg])
    order = allv.argsort(kind="mergesort")
    ranks = np.empty(allv.size, dtype=float)
    ranks[order] = np.arange(1, allv.size + 1, dtype=float)
    # 处理并列：同值取平均秩
    sorted_v = allv[order]
    i = 0
    while i < sorted_v.size:
        j = i
        while j + 1 < sorted_v.size and sorted_v[j + 1] == sorted_v[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    r_pos = ranks[:pos.size].sum()
    return float((r_pos - pos.size * (pos.size + 1) / 2.0) / (pos.size * neg.size))


def plot(data, out_png: Path, title: str) -> None:
    fig, axes = plt.subplots(2, 3, figsize=(15, 8))
    for ax, s in zip(axes.ravel(), SCORERS):
        k, u = data[s]["known"], data[s]["unknown"]
        if k.size == 0 and u.size == 0:
            ax.set_axis_off()
            continue
        allv = np.concatenate([k, u]) if k.size and u.size else (k if k.size else u)
        lo, hi = np.percentile(allv, 1), np.percentile(allv, 99)
        if hi <= lo:
            hi = lo + 1e-6
        bins = np.linspace(lo, hi, 41)
        ax.hist(k, bins=bins, density=True, alpha=0.55, color=C_KNOWN, label="已知（known）")
        ax.hist(u, bins=bins, density=True, alpha=0.55,
                color=C_UNKNOWN, label="未知（unknown）")
        ax.set_xlim(lo, hi)
        ax.set_title(f"{LABELS[s]}\nAUROC = {auroc(u, k):.4f}", fontsize=11)
        ax.set_yticks([])
        ax.set_xlabel("未知度分数（越高越像未知类）", fontsize=9)
        ax.grid(axis="x", ls=":", alpha=0.5)
    axes[0, 0].legend(fontsize=9, frameon=False)
    fig.suptitle(title, fontsize=13)
    fig.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=180)
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser(description="已知/未知未知度分布图")
    ap.add_argument("--scores", type=str, default=None, help="单个 scores.csv")
    ap.add_argument("--pattern", type=str, default=None, help="glob，如 research_out/eval/S1_s*\\scores.csv")
    ap.add_argument("--out-dir", type=str, default="research_out/figures")
    ap.add_argument("--title", type=str, default=None)
    args = ap.parse_args()

    if not args.scores and not args.pattern:
        ap.error("需要 --scores 或 --pattern")
    if args.scores:
        paths = [Path(args.scores)]
        stem = Path(args.scores).parent.name
    else:
        paths = [Path(p) for p in sorted(glob.glob(args.pattern))]
        stem = Path(args.pattern).parent.name.replace("*", "").replace("S1_s", "S1_3seeds")
        if "*" in Path(args.pattern).parent.name:
            stem = "merged"
    if not paths:
        print("没有匹配到 scores.csv")
        return 1

    data = load_scores(paths)
    n_known = sum(data[s]["known"].size for s in SCORERS) or 0
    n_unknown = sum(data[s]["unknown"].size for s in SCORERS) or 0
    if n_known == 0 or n_unknown == 0:
        print(f"读取失败：known={n_known} unknown={n_unknown}（检查 source 列是否含 known/unknown）")
        return 2
    out_dir = Path(args.out_dir)
    title = args.title or f"{stem} 已知与未知的未知度分布"
    png = out_dir / f"score_distribution_{stem}.png"
    plot(data, png, title)

    rows = []
    for s in SCORERS:
        k, u = data[s]["known"], data[s]["unknown"]
        if k.size == 0 or u.size == 0:
            continue
        rows.append({
            "scorer": s,
            "n_known": int(k.size),
            "n_unknown": int(u.size),
            "mean_known": round(float(np.mean(k)), 4),
            "mean_unknown": round(float(np.mean(u)), 4),
            "median_known": round(float(np.median(k)), 4),
            "median_unknown": round(float(np.median(u)), 4),
            "auroc": round(auroc(u, k), 4),
        })
    csv_path = out_dir / f"score_separation_{stem}.csv"
    out_dir.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"图：{png}")
    print(f"表：{csv_path}")
    for r in rows:
        print(f"  {r['scorer']:>12s}  AUROC={r['auroc']:.4f}  known 中位={r['median_known']}  unknown 中位={r['median_unknown']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
