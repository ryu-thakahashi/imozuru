#!/usr/bin/env python3
"""飽和の閾値の実測（後から再計算）。

`frontier.py probe --experiment` で毎周記録したプローブと、取得の記録 fetch-log.jsonl から、
「閾値を t にしていたら、どのプローブで止まり、そのとき最終的な原文の何割を手にしていたか」を閾値ごとに計算する。

正解の代わりは「止めずに掘り続けて最後に手にした原文（OK で保存したもの）」。系統は fetch-log の origin
（無ければ原文の名前）で数え、同じ一次出典の引き写しは1つにまとめる。
任意で <topic>/satexp-labels.json に {"原文の名前": {"adds": true, "note": "..."}} を置くと、
止めた時点で取りこぼした原文のうち「論点に新しい事実を足すもの」を別に数える。

使い方: python tools/saturation_replay.py <topic> [--thresholds 0.5,0.6,0.7,0.75,0.8,0.9] [--out satexp-report.md]
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

MIN_HITS = 8
MIN_ROUTES = 2


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(topic: Path) -> tuple[list[dict], list[dict], dict]:
    state = json.loads((topic / "frontier.json").read_text(encoding="utf-8"))
    probes = sorted(state["probes"], key=lambda p: p["probe_seq"])
    sources = []
    for line in (topic / "fetch-log.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("status") == "OK":
            sources.append({"name": r["name"], "at": _ts(r["at"]),
                            "lineage": r.get("origin") or r["name"]})
    labels_path = topic / "satexp-labels.json"
    labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}
    return probes, sources, labels


def eligible(p: dict, t: float) -> bool:
    """実装の停止条件のうち、既知率・件数・経路の数だけを見る（論点の充足はこの実験では別に扱う）。"""
    return (p["total_hits"] >= MIN_HITS and len(p.get("routes") or []) >= MIN_ROUTES
            and p["known_rate"] is not None and p["known_rate"] >= t)


def held_at(sources: list[dict], probe: dict) -> list[dict]:
    at = _ts(probe["at"])
    return [s for s in sources if s["at"] <= at]


def lineages(items: list[dict]) -> set[str]:
    return {s["lineage"] for s in items}


def stop_index(probes: list[dict], t: float, consecutive: int) -> int | None:
    run = 0
    for i, p in enumerate(probes):
        run = run + 1 if eligible(p, t) else 0
        if run >= consecutive:
            return i
    return None


def report(topic: Path, thresholds: list[float]) -> str:
    probes, sources, labels = load(topic)
    final = lineages(sources)
    out = [f"# 飽和の閾値の実測: {topic.name}", "",
           f"最終的に手にした原文: {len(sources)} 本（系統 {len(final)}）。プローブ {len(probes)} 回。", "",
           "## プローブごとの記録", "",
           "| # | 時刻 | 既知/件数 | 既知率 | 経路 | 既知の集合 | 捕獲再捕獲の総数見積もり | その時点の原文（系統） |",
           "|---|---|---|---|---|---|---|---|"]
    for i, p in enumerate(probes):
        held = held_at(sources, p)
        k = p.get("known_set_size")
        est = f"{k * p['total_hits'] / p['known_hits']:.0f}" if k and p["known_hits"] else "—"
        out.append(f"| {i + 1} | {p['at'][:16]} | {p['known_hits']}/{p['total_hits']} | {p['known_rate']:.2f} | "
                   f"{len(p.get('routes') or [])} | {k if k is not None else '—'} | {est} | "
                   f"{len(held)}（{len(lineages(held))}） |")
    for consecutive in (1, 2):
        title = "1回超えたら止める（今の決まり）" if consecutive == 1 else "2回続けて超えたら止める"
        out += ["", f"## 閾値ごとの止まり方: {title}", "",
                "| 閾値 | 止まるプローブ | 手にしていた系統の割合 | 取りこぼした原文 | うち論点に事実を足すもの |",
                "|---|---|---|---|---|"]
        for t in thresholds:
            i = stop_index(probes, t, consecutive)
            if i is None:
                out.append(f"| {t:.2f} | 止まらない | 100% | 0 | 0 |")
                continue
            held = held_at(sources, probes[i])
            missed = [s for s in sources if s not in held]
            adds = [s["name"] for s in missed if labels.get(s["name"], {}).get("adds")]
            share = len(lineages(held)) / len(final) if final else 1
            out.append(f"| {t:.2f} | {i + 1} 回目 | {share:.0%} | {len(missed)} | {len(adds)}"
                       f"{'（' + '・'.join(adds) + '）' if adds else ''} |")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("topic", type=Path)
    ap.add_argument("--thresholds", default="0.5,0.6,0.7,0.75,0.8,0.9")
    ap.add_argument("--out", default="satexp-report.md")
    a = ap.parse_args()
    text = report(a.topic, [float(x) for x in a.thresholds.split(",")])
    (a.topic / a.out).write_text(text, encoding="utf-8")
    print(f"→ {a.topic / a.out}")


if __name__ == "__main__":
    main()
