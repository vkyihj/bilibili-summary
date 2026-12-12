#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""asr.py —— 把 16k 单声道 wav 转成文字。

三条路，按优先级：
  1. config.sh 里的 ASR_CMD（自定义命令模板，最灵活）
  2. ASR_ENGINE=local → whisper.cpp 的 whisper-cli
  3. ASR_ENGINE=cloud → OpenAI 兼容的 /audio/transcriptions

只用标准库；云端那条是手写的 multipart，不依赖 requests。

用法：
  asr.py --audio cache/BVxxx.16k.wav --out videos/BVxxx/transcript.txt

退出码：0 成功 / 6 未配置 / 7 执行或接口失败
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

PLACEHOLDERS = ("{audio}", "{out}", "{lang}")


class AsrError(Exception):
    """带退出码的错误：6 未配置 / 7 执行或接口失败。"""

    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def run_local(audio: str, out_prefix: str) -> None:
    cmd_tmpl = env("ASR_CMD")
    lang = env("ASR_LANG", "zh") or "zh"

    if cmd_tmpl:
        cmd = (cmd_tmpl.replace("{audio}", audio)
                       .replace("{out}", out_prefix)
                       .replace("{lang}", lang))
        print(f"   执行：{cmd}", file=sys.stderr)
        p = subprocess.run(cmd, shell=True)
        if p.returncode != 0:
            raise AsrError(7, f"❌ ASR 命令失败（退出码 {p.returncode}）")
        return

    binary = env("ASR_BIN") or shutil.which("whisper-cli") or ""
    if not binary:
        raise AsrError(6,
            "❌ 找不到 whisper-cli。二选一：\n"
            "   1) 在 config.sh 的 ASR_BIN 填绝对路径\n"
            "   2) 改用 ASR_ENGINE=cloud")
    model = env("ASR_MODEL_PATH")
    if not model:
        raise AsrError(6, "❌ ASR_MODEL_PATH 为空（whisper.cpp 的 ggml 模型路径）")
    if not os.path.exists(model):
        raise AsrError(6, f"❌ 模型文件不存在：{model}")

    cmd = [binary, "-m", model, "-f", audio, "-l", lang,
           "-otxt", "-of", out_prefix, "-nt"]
    print("   执行：" + " ".join(cmd), file=sys.stderr)
    p = subprocess.run(cmd)
    if p.returncode != 0:
        raise AsrError(7, f"❌ whisper-cli 失败（退出码 {p.returncode}）")


def run_cloud(audio: str) -> str:
    base = env("ASR_BASE_URL")
    key = env("ASR_API_KEY")
    model = env("ASR_MODEL", "whisper-1")
    if not (base and key):
        raise AsrError(6, "❌ 云端 ASR 未配置：ASR_BASE_URL / ASR_API_KEY")

    url = base.rstrip("/") + "/audio/transcriptions"
    boundary = "----bili" + uuid.uuid4().hex
    lang = env("ASR_LANG", "zh")

    with open(audio, "rb") as f:
        audio_bytes = f.read()
    mime = mimetypes.guess_type(audio)[0] or "audio/wav"

    parts: list[bytes] = []

    def field(name: str, value: str) -> None:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
            f"{value}\r\n".encode())

    field("model", model)
    field("language", lang)
    field("response_format", "json")
    parts.append(
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
         f"filename=\"{os.path.basename(audio)}\"\r\nContent-Type: {mime}\r\n\r\n").encode()
        + audio_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)

    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Authorization": f"Bearer {key}",
    })
    print(f"   上传 {len(audio_bytes)/1024/1024:.1f} MB → {url}", file=sys.stderr)
    try:
        timeout = int(env("ASR_TIMEOUT", "900") or 900)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise AsrError(7, "❌ ASR 接口 HTTP %s：%s" %
                         (e.code, e.read().decode("utf-8", "replace")[:300]))
    except urllib.error.URLError as e:
        raise AsrError(7, f"❌ 连不上 ASR 端点：{e.reason}")

    text = (data.get("text") or "").strip()
    if not text:
        raise AsrError(7, "❌ ASR 返回空文本：" + json.dumps(data, ensure_ascii=False)[:200])
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if env("ASR_ENABLE", "0") != "1":
        raise AsrError(6, "❌ config.sh 里 ASR_ENABLE=0")

    if not os.path.exists(args.audio):
        raise AsrError(2, f"❌ 音频不存在：{args.audio}")

    engine = (env("ASR_ENGINE", "local") or "local").lower()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)

    if engine == "cloud":
        text = run_cloud(args.audio)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"✅ {args.out}", file=sys.stderr)
        return 0

    # local：whisper.cpp 的 -otxt 会写成 <prefix>.txt
    prefix = os.path.splitext(args.out)[0]
    run_local(args.audio, prefix)
    txt = prefix + ".txt"
    if not os.path.exists(txt):
        raise AsrError(7, f"❌ 没找到输出文件 {txt}（检查 whisper-cli 参数）")
    os.replace(txt, args.out)
    print(f"✅ {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AsrError as e:
        print(e.msg, file=sys.stderr)
        sys.exit(e.code)
