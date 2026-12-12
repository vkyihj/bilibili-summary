#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""report.py —— 把一次或多次运行的 result.json 汇总成一个 JSON。

只被 bili.sh 的 --json 模式调用：
  report.py --dir <临时目录> --mode <模式>

临时目录里每个视频一组文件：
  <seq>.meta          target \t exit \t elapsed_sec \t outdir
  <seq>.result.json   bili_api.py 落盘的 result.json（可能不存在）

输出到 stdout 的只有一个 JSON 对象；解释失败的原因交给调用方。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time


def load_result(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def build_item(meta_path: str, mode: str) -> dict:
    with open(meta_path, encoding="utf-8") as f:
        line = f.readline().rstrip("\n")
    parts = line.split("\t")
    while len(parts) < 6:
        parts.append("")
    target, exit_s, elapsed_s, outdir, llm_path, page_s = parts[:6]

    try:
        code = int(exit_s)
    except ValueError:
        code = 1
    try:
        elapsed = int(elapsed_s)
    except ValueError:
        elapsed = 0

    item = {
        "target": target,
        "ok": code == 0,
        "bvid": "",
        "title": "",
        "outdir": outdir,
        "duration": 0,
        "has_summary": False,
        "has_transcript": False,
        "chapters": 0,
        "pages": 0,
        "summary_path": "",
        "transcript_path": "",
        "transcript_ts_path": "",
        "llm_path": llm_path,
        "page": int(page_s) if page_s.isdigit() else None,
        "reason": "",
        "part": "",
        "exit": code,
        "elapsed_sec": elapsed,
    }

    result_path = meta_path[:-5] + ".result.json"
    data = load_result(result_path)
    if data:
        item.update({
            "bvid": data.get("bvid", ""),
            "title": data.get("title", ""),
            "outdir": data.get("outdir") or outdir,
            "duration": data.get("duration", 0),
            "has_summary": bool(data.get("has_summary")),
            "has_transcript": bool(data.get("has_transcript")),
            "chapters": data.get("chapters", 0),
            "pages": data.get("pages", 0),
            "summary_path": data.get("summary_path", ""),
            "transcript_path": data.get("transcript_path", ""),
            "transcript_ts_path": data.get("transcript_ts_path", ""),
            "reason": data.get("reason", ""),
            "part": data.get("part", ""),
        })
    if "page" in data:
        item["page"] = data.get("page")

    return item


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--mode", default="")
    args = ap.parse_args()

    metas = []
    try:
        names = os.listdir(args.dir)
    except OSError:
        names = []
    for name in names:
        if name.endswith(".meta"):
            metas.append(os.path.join(args.dir, name))
    metas.sort()

    results = []
    for path in metas:
        try:
            results.append(build_item(path, args.mode))
        except OSError:
            continue

    payload = {
        "ok": all(r["ok"] for r in results) if results else False,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "mode": args.mode,
        "count": len(results),
        "results": results,
    }
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
