#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在伪终端（PTY）里运行命令，stdin 是 tty，stdout / stderr 仍可分别采集。

用于回归测试里验证依赖 `[ -t 0 ]` 的交互分支（ask、批量偏好询问、多 P 选择）。

用法：
  pty_drive.py --input $'y\n' --stdout out.txt --stderr err.txt -- bash bili.sh ...
退出码为子进程退出码；超时返回 124。
"""

from __future__ import annotations

import argparse
import os
import pty
import subprocess
import sys
import termios


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="", help="预先写入伪终端 stdin 的文本")
    ap.add_argument("--input-file", default="",
                    help="从文件读入预先写入 stdin 的文本（保留换行）")
    ap.add_argument("--stdout", required=True)
    ap.add_argument("--stderr", required=True)
    ap.add_argument("--cwd", default="")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("缺少要执行的命令", file=sys.stderr)
        return 2

    if args.input_file:
        with open(args.input_file, encoding="utf-8") as fi:
            args.input = fi.read()

    master, slave = pty.openpty()
    attrs = termios.tcgetattr(slave)
    attrs[3] &= ~termios.ECHO          # 关闭回显，避免输入混进终端输出
    termios.tcsetattr(slave, termios.TCSANOW, attrs)

    with open(args.stdout, "wb") as fo, open(args.stderr, "wb") as fe:
        proc = subprocess.Popen(
            cmd,
            stdin=slave,
            stdout=fo,
            stderr=fe,
            cwd=args.cwd or None,
            env=os.environ.copy(),
        )
        os.close(slave)
        try:
            if args.input:
                os.write(master, args.input.encode("utf-8"))
            rc = proc.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            rc = 124
        finally:
            os.close(master)
    return rc


if __name__ == "__main__":
    sys.exit(main())
