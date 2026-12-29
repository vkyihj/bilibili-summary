#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归测试用的 bili_api.py 替身：不访问网络，按目标返回固定结果。

行为与真实脚本的 CLI 对齐：
  正常模式：stdout 只打印 outdir，并把 result.json 写到 outdir；
  --list-pages：按 page<TAB>part 输出分 P 列表。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

PAGES = {
    "BV1MULTI0001": [("1", "P1 标题"), ("2", "P2 标题"), ("3", "P3 标题")],
}
API_ERRORS = {
    "BV1FAIL00005": (5, "接口异常（测试）"),
    "BV1BAD00002": (2, "视频不存在（测试）"),
}
LIST_ERRORS = {
    "BV1BAD00002": (2, "取分P列表失败（测试）"),
}


def parse_pages(spec: str, all_pages: list[int]) -> set[int]:
    if not spec or spec.strip().lower() == "all":
        return set(all_pages)
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                lo, hi = int(a), int(b)
                if lo > hi:
                    return set()
                out.update(range(lo, hi + 1))
            else:
                out.add(int(part))
        except ValueError:
            return set()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--page", type=int, default=0)
    ap.add_argument("--list-pages", action="store_true")
    ap.add_argument("--pages", default="")
    ap.add_argument("--out", default="videos")
    args = ap.parse_args()
    bvid = args.target

    if args.list_pages:
        if bvid in LIST_ERRORS:
            code, msg = LIST_ERRORS[bvid]
            print(f"❌ {msg}", file=sys.stderr)
            return code
        pages = PAGES.get(bvid, [("1", "")])
        chosen = parse_pages(args.pages, [int(p) for p, _ in pages])
        if not chosen:
            print(f"❌ 分P 选择无效：{args.pages}", file=sys.stderr)
            return 2
        for p, part in pages:
            if int(p) in chosen:
                print(f"{p}\t{part}")
        return 0

    if bvid in API_ERRORS:
        code, msg = API_ERRORS[bvid]
        print(f"❌ {msg}", file=sys.stderr)
        return code

    pages = PAGES.get(bvid, [("1", "")])
    page_no = args.page or 1
    page = next((p for p in pages if int(p[0]) == page_no), None)
    if page is None:
        print(f"❌ 没有这个分 P：{page_no}", file=sys.stderr)
        return 2

    root = os.path.join(args.out, f"测试视频_{bvid}_20260101-0000")
    multi = len(pages) > 1
    outdir = os.path.join(root, f"P{page_no}") if multi else root
    os.makedirs(outdir, exist_ok=True)
    if multi:
        with open(os.path.join(root, "video.json"), "w", encoding="utf-8") as f:
            json.dump({"bvid": bvid, "title": "测试视频",
                       "pages": [{"page": int(p), "part": part}
                                 for p, part in pages]},
                      f, ensure_ascii=False, indent=2)

    summary_path = os.path.join(outdir, "summary.md")
    transcript_path = os.path.join(outdir, "transcript.txt")
    transcript_ts_path = os.path.join(outdir, "transcript_ts.txt")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(f"# 测试视频 {bvid}\n\n测试官方总结\n")
    with open(transcript_path, "w", encoding="utf-8") as f:
        f.write("测试字幕第一句\n测试字幕第二句\n")
    with open(transcript_ts_path, "w", encoding="utf-8") as f:
        f.write("[00:00] 测试字幕第一句\n[00:02] 测试字幕第二句\n")

    result = {
        "ok": True, "bvid": bvid, "title": f"测试视频 {bvid}",
        "outdir": outdir, "has_summary": True, "has_transcript": True,
        "coverage": 1.0, "judge": 1, "lan": "builtin",
        "duration": 120, "reason": "", "page": page_no,
        "pages": len(pages), "part": page[1],
        "summary_path": summary_path,
        "transcript_path": transcript_path,
        "transcript_ts_path": transcript_ts_path,
        "chapters": 0,
    }
    with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(outdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
