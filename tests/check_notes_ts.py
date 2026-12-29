#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_notes_ts.py —— 核对 summary_llm_notes.md 里的时间戳能否在
transcript_ts.txt 中找到对应的字幕行。

用法：
  python3 tests/check_notes_ts.py [videos目录] [--detail]

只读本地产物，不访问网络。每个视频目录（含 P<N>/）里同时有
summary_llm_notes.md 与 transcript_ts.txt 才会检查。

退出码：0 全部命中 / 1 存在不在 transcript_ts.txt 中的时间戳。
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys

TS_LINE = re.compile(r"^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]\s*(.*)$")
NOTE_TS = re.compile(
    r"\[(\d{1,2}):(\d{2})(?::(\d{2}))?"
    r"(?:\s*[-–~]\s*(\d{1,2}):(\d{2})(?::(\d{2}))?)?\]")


def to_sec(a: str, b: str, c: str | None) -> int:
    if c:
        return int(a) * 3600 + int(b) * 60 + int(c)
    return int(a) * 60 + int(b)


def fmt(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def load_transcript(path: str) -> list[tuple[int, str]]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = TS_LINE.match(line.rstrip("\n"))
            if m:
                a, b, c, text = m.groups()
                rows.append((to_sec(a, b, c), text))
    return rows


def heading_of(line: str) -> str:
    s = NOTE_TS.sub("", line)
    s = s.replace("**", "").strip()
    return re.sub(r"^[-*]\s*", "", s)


def check_pair(md_path: str, detail: bool) -> tuple[int, int, int, int]:
    tsf = os.path.join(os.path.dirname(md_path), "transcript_ts.txt")
    rows = load_transcript(tsf)
    starts = {t for t, _ in rows}
    sorted_ts = sorted(starts)

    entries = []
    for line in open(md_path, encoding="utf-8").read().splitlines():
        refs = NOTE_TS.findall(line)
        if not refs:
            continue
        vals = []
        for a, b, c, d, e, f in refs:
            vals.append(to_sec(a, b, c))
            if d:
                vals.append(to_sec(d, e, f))
        entries.append((heading_of(line), vals))

    total = exact = near = missing = 0
    for head, vals in entries:
        for v in vals:
            total += 1
            if v in starts:
                exact += 1
            else:
                closest = min(sorted_ts, key=lambda x: abs(x - v)) if sorted_ts else None
                if closest is not None and abs(closest - v) <= 2:
                    near += 1
                    if detail:
                        print(f"    ~ {fmt(v)} 最近 {fmt(closest)}：{head}")
                else:
                    missing += 1
                    print(f"    ✗ {fmt(v)} 在 transcript_ts.txt 找不到：{head}")
            if detail and v in starts:
                sample = " / ".join(txt for t, txt in rows if t == v)[:70]
                print(f"    {fmt(v)} {head}  ←  {sample}")

    rel = os.path.relpath(md_path)
    print(f"{rel}: 条目 {len(entries)} · 时间戳 {total} · 命中 {exact}"
          + (f" · 偏差≤2s {near}" if near else "")
          + (f" · 缺失 {missing}" if missing else ""))
    return total, exact, near, missing


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="?", default=None)
    ap.add_argument("--detail", action="store_true", help="逐条打印对应字幕开头")
    args = ap.parse_args()

    root = args.videos
    if not root:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = os.environ.get("OUTPUT_DIR", "")
        root = env if env else os.path.join(here, "videos")

    mds = sorted(glob.glob(os.path.join(root, "summary_llm_notes.md"))
                 + glob.glob(os.path.join(root, "*", "summary_llm_notes.md"))
                 + glob.glob(os.path.join(root, "*", "P*", "summary_llm_notes.md")))
    if not mds:
        print(f"没有找到 summary_llm_notes.md：{root}")
        return 1

    total = exact = near = missing = 0
    for md in mds:
        if not os.path.exists(os.path.join(os.path.dirname(md), "transcript_ts.txt")):
            continue
        t, e, n, m = check_pair(md, args.detail)
        total += t
        exact += e
        near += n
        missing += m

    print(f"\n合计：时间戳 {total} · 命中 {exact} · 偏差≤2s {near} · 缺失 {missing}")
    return 0 if missing == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
