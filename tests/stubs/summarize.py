#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归测试用的 summarize.py 替身：不访问 LLM。

环境变量：
  FAKE_LLM_MARKER  每次调用追加一行 JSON，记录 mode / in / out
  FAKE_LLM_FAIL=1  模拟 LLM 失败，退出码 7
"""

from __future__ import annotations

import argparse
import json
import os
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--duration", type=float, default=0)
    ap.add_argument("--mode", default="")
    ap.add_argument("--chapters", default="")
    args = ap.parse_args()

    marker = os.environ.get("FAKE_LLM_MARKER", "")
    if marker:
        with open(marker, "a", encoding="utf-8") as f:
            f.write(json.dumps({"mode": args.mode, "in": args.src,
                                "out": args.dst}, ensure_ascii=False) + "\n")

    if os.environ.get("FAKE_LLM_FAIL", "") == "1":
        print("❌ 模拟 LLM 失败", file=sys.stderr)
        return 7

    os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
    with open(args.dst, "w", encoding="utf-8") as f:
        f.write(f"# {args.title}\n\n## 结论\n测试 LLM 输出\n")
    print(f"✅ {args.dst}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
