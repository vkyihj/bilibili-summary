#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bili_audio.py —— 取音频并转成 ASR 可用的 16k 单声道 wav。

为什么不用 yt-dlp：
  只需要一条音频轨，直接打 playurl 接口（匿名即可，实测通过），
  少一个依赖，也少一次第三方解析。

用法：
  bili_audio.py BV1xxxxxxxxx [--page 2] [--cache DIR] [--keep]

输出：最后一行打印 wav 路径，其余信息走 stderr。
退出码：0 成功 / 2 参数错 / 5 网络或接口错
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bili_api import (BiliError, cookie_header, fetch_view, http_json,  # noqa: E402
                      parse_bvid, signed, wbi_mixin)

UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")


def pick_audio(cid: int, bvid: str, cookie: str) -> str:
    mix = wbi_mixin(cookie)
    qs = signed({"bvid": bvid, "cid": cid, "fnval": 16, "fourk": 0}, mix)
    r = http_json("https://api.bilibili.com/x/player/wbi/playurl?" + qs, cookie)
    if r.get("code") != 0:
        raise BiliError(5, f"playurl 失败：{r.get('code')} {r.get('message')}")
    dash = (r.get("data") or {}).get("dash") or {}
    audio = dash.get("audio") or []
    if not audio:
        raise BiliError(5, "这条视频没有可下载的音频轨（可能是付费/番剧）")
    # 选码率最高的一条
    best = max(audio, key=lambda a: a.get("bandwidth", 0))
    url = best.get("baseUrl") or best.get("base_url")
    if not url:
        raise BiliError(5, "音频直链为空")
    print(f"   音频轨 {best.get('bandwidth', 0)//1000} kbps", file=sys.stderr)
    return url


def download(url: str, dst: str, cookie: str) -> None:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Cookie": cookie,
        "Referer": "https://www.bilibili.com/",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
            shutil.copyfileobj(r, f, length=256 * 1024)
    except urllib.error.HTTPError as e:
        raise BiliError(5, f"音频下载被拒绝 HTTP {e.code}"
                           "（CDN 防盗链、地区限制或链接过期）")
    except urllib.error.URLError as e:
        raise BiliError(5, f"音频下载失败：{e.reason}")
    size = os.path.getsize(dst)
    if size < 1024:
        raise BiliError(5, f"下载的音频过小（{size} 字节），可能被风控")
    print(f"   已下载 {size/1024/1024:.1f} MB", file=sys.stderr)


def to_wav(src: str, dst: str) -> None:
    if not shutil.which("ffmpeg"):
        raise BiliError(5, "找不到 ffmpeg，请先 pkg install ffmpeg")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src,
           "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", dst]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise BiliError(5, "ffmpeg 转码失败：" + (p.stderr or "")[-300:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--page", type=int, default=0)
    ap.add_argument("--cache", default=os.environ.get("CACHE_DIR", "cache"))
    ap.add_argument("--keep", action="store_true", help="保留 m4a 源文件")
    args = ap.parse_args()

    try:
        cookie = cookie_header()
        bvid, page_no = parse_bvid(args.target)
        v = fetch_view(bvid, cookie)
        pages = v.get("pages") or []
        page = next((p for p in pages if p.get("page") == (args.page or page_no)), None)
        cid = (page or {}).get("cid") or v.get("cid")
        if not cid:
            raise BiliError(2, "取不到 cid")

        os.makedirs(args.cache, exist_ok=True)
        m4a = os.path.join(args.cache, f"{bvid}.m4a")
        wav = os.path.join(args.cache, f"{bvid}.16k.wav")

        print("   解析音频直链…", file=sys.stderr)
        url = pick_audio(cid, bvid, cookie)
        print("   下载音频…", file=sys.stderr)
        download(url, m4a, cookie)
        print("   转 16k 单声道 wav…", file=sys.stderr)
        to_wav(m4a, wav)
        if not args.keep:
            os.remove(m4a)

        print(wav)
        return 0
    except BiliError as e:
        print(f"❌ {e.msg}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
