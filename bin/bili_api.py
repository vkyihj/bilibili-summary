#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bili_api.py —— 取 B站官方 AI 总结 / 逐句字幕，落盘到 videos/<BV>/。

只用标准库，无第三方依赖（armv7 + Python 3.14 上零编译）。

数据都来自同一个接口 x/web-interface/view/conclusion/get：
  data.model_result.summary       整体摘要（官方 AI 总结）
  data.model_result.outline[]     分段提纲（含时间戳）
  data.model_result.subtitle[]    逐句字幕（总结缺失时有时仍有）

凭据从环境变量读（由 bili.sh 从 config.sh 导出）：
  BILI_SESSDATA / BILI_BILI_JCT / BILI_DEDEUSERID / BILI_BUVID3 / BILI_BUVID4

用法：
  bili_api.py BV1xxxxxxxxx [--page 2] [--out DIR] [--json]

退出码：0 有官方总结 / 2 视频不存在 / 3 未登录 / 4 无官方总结 / 5 网络或风控
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]

VERBOSE = os.environ.get("VERBOSE", "0").strip() == "1"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cookieutil import build_header, parse_cookie  # noqa: E402


class BiliError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def log(msg: str) -> None:
    if VERBOSE:
        print(f"[bili_api] {msg}", file=sys.stderr)


# ---------------------------------------------------------------- 凭据

def cookie_header() -> str:
    """整段 cookie（BILI_COOKIE）优先；没有才用分字段。

    整段粘贴是推荐用法：用户直接贴浏览器里那一长串，程序自己截取。
    """
    raw = os.environ.get("BILI_COOKIE", "").strip()
    if raw:
        fields = parse_cookie(raw)
        if not fields.get("SESSDATA"):
            raise BiliError(3, "BILI_COOKIE 里没识别到 SESSDATA（可能粘漏了）")
        log("使用整段 cookie：" + ", ".join(f"{k}({len(v)})" for k, v in fields.items()))
        return build_header(fields)

    parts = []
    for env, name in (("BILI_SESSDATA", "SESSDATA"),
                      ("BILI_BILI_JCT", "bili_jct"),
                      ("BILI_DEDEUSERID", "DedeUserID"),
                      ("BILI_BUVID3", "buvid3"),
                      ("BILI_BUVID4", "buvid4")):
        val = os.environ.get(env, "").strip()
        if val:
            parts.append(f"{name}={val}")
    if not any(p.startswith("SESSDATA=") for p in parts):
        raise BiliError(3, "没有配置 B站凭据：BILI_COOKIE 或 BILI_SESSDATA 至少填一个")
    return "; ".join(parts)


# ---------------------------------------------------------------- HTTP

def bili_retries() -> int:
    """B站接口重试次数，读 BILI_RETRIES，默认 2。"""
    raw = os.environ.get("BILI_RETRIES", "2").strip()
    try:
        return max(0, int(float(raw)))
    except ValueError:
        return 2


def http_json(url: str, cookie: str, retries: int | None = None) -> dict:
    if retries is None:
        retries = bili_retries()
    headers = {
        "User-Agent": UA,
        "Cookie": cookie,
        "Referer": "https://www.bilibili.com/",
        "Accept": "application/json, text/plain, */*",
    }
    last = None
    for attempt in range(retries + 1):
        log(f"GET {url[:120]}")
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
                if data.get("code") == -504 and attempt < retries:
                    log(f"接口 -504，重试 {attempt + 1}/{retries}")
                    time.sleep(2 + attempt * 2)
                    continue
                return data
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 412 and attempt < retries:      # 风控，退避
                log(f"412 风控，重试 {attempt + 1}/{retries}")
                time.sleep(3 + attempt * 3)
                continue
            raise BiliError(5, f"HTTP {e.code}（多半是风控，稍后再试）")
        except urllib.error.URLError as e:
            last = e
            if attempt < retries:
                log(f"网络错误，重试 {attempt + 1}/{retries}（{getattr(e, 'reason', e)}）")
                time.sleep(2)
                continue
            raise BiliError(5, f"网络错误：{e.reason}")
        except json.JSONDecodeError:
            raise BiliError(5, "接口返回的不是 JSON（可能被风控页拦截）")
    raise BiliError(5, f"请求失败：{last}")


def wbi_mixin(cookie: str) -> str:
    nav = http_json("https://api.bilibili.com/x/web-interface/nav", cookie)
    img = (nav.get("data") or {}).get("wbi_img") or {}
    if not img.get("img_url"):
        raise BiliError(5, "拿不到 WBI 密钥")
    ik = img["img_url"].rsplit("/", 1)[-1].split(".")[0]
    sk = img["sub_url"].rsplit("/", 1)[-1].split(".")[0]
    raw = ik + sk
    return "".join(raw[i] for i in MIXIN_TAB)[:32]


def signed(params: dict, mix: str) -> str:
    p = dict(params)
    p["wts"] = int(time.time())
    clean = {k: "".join(c for c in str(v) if c not in "!'()*")
             for k, v in p.items()}
    qs = urllib.parse.urlencode(sorted(clean.items()))
    p["w_rid"] = hashlib.md5((qs + mix).encode("utf-8")).hexdigest()
    return urllib.parse.urlencode(p)


# ---------------------------------------------------------------- 接口

def parse_bvid(text: str) -> tuple[str, int]:
    text = text.strip()
    if re.fullmatch(r"BV[0-9A-Za-z]{10}", text):
        return text, 1
    m = re.search(r"(BV[0-9A-Za-z]{10})", text)
    if m:
        pm = re.search(r"[?&]p=(\d+)", text)
        return m.group(1), int(pm.group(1)) if pm else 1
    if "b23.tv" in text:
        req = urllib.request.Request(text, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            return parse_bvid(r.geturl())
    raise BiliError(2, f"认不出 BV 号：{text}")


def fetch_view(bvid: str, cookie: str) -> dict:
    r = http_json("https://api.bilibili.com/x/web-interface/view?" +
                  urllib.parse.urlencode({"bvid": bvid}), cookie)
    if r.get("code") != 0:
        raise BiliError(2, f"取视频信息失败：{r.get('code')} {r.get('message')}")
    return r["data"]


def fetch_judge(bvid: str, cid: int, mid: int, cookie: str, mix: str):
    try:
        r = http_json("https://api.bilibili.com/x/web-interface/view/conclusion/judge?" +
                      signed({"bvid": bvid, "cid": cid, "up_mid": mid}, mix), cookie)
        return (r.get("data") or {}).get("judge")
    except BiliError:
        return None


def fetch_conclusion(bvid: str, cid: int, mid: int, cookie: str, mix: str) -> dict:
    r = http_json("https://api.bilibili.com/x/web-interface/view/conclusion/get?" +
                  signed({"bvid": bvid, "cid": cid, "up_mid": mid}, mix), cookie)
    code = r.get("code")
    if code in (-101, -403):
        raise BiliError(3, f"未登录或 cookie 失效（{code} {r.get('message')}）")
    if code != 0:
        raise BiliError(5, f"接口异常：{code} {r.get('message')}")
    return r.get("data") or {}


def fetch_legacy_subs(bvid: str, cid: int, cookie: str, mix: str, tries: int = 4):
    """兜底字幕：只采信**签名接口**也列出的轨道。

    实测：对没有字幕的视频，未签名的 x/player/v2 会间歇返回**别人的**字幕
    （内容与视频无关）。不校验就会把错误内容当成本视频的转写。
    """
    for _ in range(tries):
        try:
            r = http_json("https://api.bilibili.com/x/player/wbi/v2?" +
                          signed({"bvid": bvid, "cid": cid}, mix), cookie)
            tracks = ((r.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
        except BiliError:
            tracks = []
        if tracks:
            url = (tracks[0].get("subtitle_url") or "").strip()
            if url:
                if url.startswith("//"):
                    url = "https:" + url
                try:
                    d = http_json(url, cookie)
                except BiliError:
                    d = {}
                body = [{"start": b.get("from", 0), "end": b.get("to", 0),
                         "content": (b.get("content") or "").strip()}
                        for b in (d.get("body") or [])]
                body = [b for b in body if b["content"]]
                if body:
                    return body, tracks[0].get("lan")
        time.sleep(1.2)
    return [], None


def fetch_view_points(bvid: str, cid: int, cookie: str, mix: str, tries: int = 2):
    """视频自带章节（UP主或站方标注）；没有就返回空列表。"""
    for _ in range(tries):
        try:
            r = http_json("https://api.bilibili.com/x/player/wbi/v2?" +
                          signed({"bvid": bvid, "cid": cid}, mix), cookie)
            pts = ((r.get("data") or {}).get("view_points") or [])
            items = []
            for p in pts:
                title = (p.get("content") or "").strip()
                if not title:
                    continue
                try:
                    items.append({"from": int(p.get("from") or 0),
                                  "to": int(p.get("to") or 0),
                                  "title": title})
                except (TypeError, ValueError):
                    continue
            if items:
                return items
        except BiliError:
            pass
        time.sleep(0.8)
    return []


# ---------------------------------------------------------------- 组装

def model_of(data: dict) -> dict:
    m = data.get("model_result") or {}
    if isinstance(m, str):
        try:
            m = json.loads(m)
        except json.JSONDecodeError:
            m = {}
    return m


def flat_subtitle(model: dict) -> list[dict]:
    out = []
    for track in (model.get("subtitle") or []):
        for seg in (track.get("part_subtitle") or []):
            txt = (seg.get("content") or "").strip()
            if txt:
                out.append({"start": seg.get("start_timestamp", 0),
                            "end": seg.get("end_timestamp", 0),
                            "content": txt})
    return out


def fmt_dur(sec) -> str:
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_ts(sec) -> str:
    sec = int(float(sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def srt_ts(sec) -> str:
    ms = int(round(float(sec or 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def header(v: dict, page: dict, bvid: str, source: str) -> list[str]:
    stat = v.get("stat") or {}
    pub = datetime.fromtimestamp(v.get("pubdate", 0), TZ).strftime("%Y-%m-%d")
    pno = page.get("page", 1)
    part = f"（P{pno}：{page.get('part')}）" if pno and pno > 1 else ""
    return [
        f"# {v.get('title', '(无标题)')}",
        "",
        f"- **UP主**：{(v.get('owner') or {}).get('name', '?')}",
        f"- **BV号**：{bvid}{part}",
        f"- **时长**：{fmt_dur(page.get('duration') or v.get('duration'))}",
        f"- **发布**：{pub}",
        f"- **数据**：播放 {stat.get('view', '?')} · 弹幕 {stat.get('danmaku', '?')}"
        f" · 点赞 {stat.get('like', '?')}",
        f"- **链接**：https://www.bilibili.com/video/{bvid}",
        f"- **来源**：{source}，抓取于 {datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}",
        "",
    ]


def render_summary(v, page, model, bvid, subs) -> str:
    lines = header(v, page, bvid, "B站官方 AI 总结（`conclusion/get`）")
    lines += ["## 一句话摘要", "", (model.get("summary") or "").strip()
              or "_（官方未给出摘要）_", ""]
    outline = model.get("outline") or []
    if outline:
        lines += ["## 分段提纲", ""]
        for sec in outline:
            ts = sec.get("timestamp")
            title = sec.get("title") or "(未命名分段)"
            lines.append(f"### {fmt_ts(ts)} {title}" if ts is not None else f"### {title}")
            lines.append("")
            for p in (sec.get("part_outline") or []):
                c = (p.get("content") or "").strip()
                if not c:
                    continue
                pts = p.get("timestamp")
                lines.append(f"- `{fmt_ts(pts)}` {c}" if pts is not None else f"- {c}")
            lines.append("")
    else:
        lines += [f"> 该视频没有分段提纲（`result_type` {model.get('result_type')}）。", ""]
    if subs:
        lines += [f"> 另有逐句字幕 {len(subs)} 句，见 `transcript.srt` / `transcript.txt`。", ""]
    return "\n".join(lines).rstrip() + "\n"


def render_transcript(v, page, bvid, subs) -> str:
    lines = header(v, page, bvid, "B站字幕轨（`player/wbi/v2`）")
    lines += ["## 说明", "", "> 该视频没有官方 AI 总结，以下是逐句字幕。", "", "## 逐句字幕", ""]
    for s in subs:
        lines.append(f"- `{fmt_ts(s['start'])}` {s['content']}")
    return "\n".join(lines) + "\n"


def safe_name(text: str, limit: int = 60) -> str:
    """把标题变成可做目录名的片段：去掉路径分隔符与控制字符，压缩空白。"""
    text = re.sub(r'[\\/:*?"<>|\r\n\t]', " ", text or "")
    text = re.sub(r"\s+", " ", text).strip().strip(".")
    text = text[:limit].rstrip(" .")
    # 全是标点/表情时退回 BV 号，避免造出 "。。。。" 这种目录
    return text if re.search(r"[0-9A-Za-z\u4e00-\u9fff]", text) else ""


def parse_pages(spec: str, all_pages: list[int]) -> set[int]:
    """'all' / '1,3-5' → 页码集合；非法输入返回空集。"""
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


def pick_outdir(root: str, title: str, bvid: str) -> str:
    """目录名：<标题>_<BV号>_<抓取时间>。

    同一个 BV 已经有目录时直接复用（更新原目录），
    避免重复运行产生多份同名视频。
    """
    os.makedirs(root, exist_ok=True)
    for name in sorted(os.listdir(root)):
        if not os.path.isdir(os.path.join(root, name)):
            continue
        if name == bvid or name.endswith("_" + bvid) or f"_{bvid}_" in name:
            return os.path.join(root, name)

    base = safe_name(title) or bvid
    stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M")
    return os.path.join(root, f"{base}_{bvid}_{stamp}")


def write_ts_txt(subs, path):
    """带 [mm:ss] 前缀的纯文本，给 LLM 用。"""
    with open(path, "w", encoding="utf-8") as f:
        for s in subs:
            f.write(f"[{fmt_ts(s['start'])}] {s['content']}\n")


def write_srt(subs, path):
    with open(path, "w", encoding="utf-8") as f:
        for i, s in enumerate(subs, 1):
            f.write(f"{i}\n{srt_ts(s['start'])} --> {srt_ts(s['end'])}\n{s['content']}\n\n")


# ---------------------------------------------------------------- 主流程

def main() -> int:
    ap = argparse.ArgumentParser(description="取 B站官方 AI 总结/字幕")
    ap.add_argument("target")
    ap.add_argument("--page", type=int, default=0)
    ap.add_argument("--list-pages", action="store_true",
                    help="只列出分P（page<TAB>标题），不落盘")
    ap.add_argument("--pages", default="",
                    help="配合 --list-pages：all 或 1,3-5")
    ap.add_argument("--out", default=os.environ.get("OUTPUT_DIR", "videos"))
    ap.add_argument("--json", action="store_true", help="打印原始 data，不落盘")
    args = ap.parse_args()

    try:
        cookie = cookie_header()
        bvid, page_no = parse_bvid(args.target)
        if args.page:
            page_no = args.page

        v = fetch_view(bvid, cookie)
        pages = v.get("pages") or []
        page = next((p for p in pages if p.get("page") == page_no), None)
        if page is None:
            if pages:
                raise BiliError(2, f"这个视频只有 {len(pages)} 个分 P")
            page = {"page": 1, "cid": v.get("cid"),
                    "part": v.get("title"), "duration": v.get("duration")}
        cid = page.get("cid") or v.get("cid")
        mid = (v.get("owner") or {}).get("mid", 0)

        if args.list_pages:
            nums = [int(p.get("page") or 0) for p in pages]
            chosen = parse_pages(args.pages, nums)
            if not chosen:
                raise BiliError(6, f"分P 选择无效：{args.pages}")
            for p in pages:
                if int(p.get("page") or 0) in chosen:
                    print(f"{p.get('page')}\t{p.get('part') or ''}")
            return 0

        mix = wbi_mixin(cookie)
        judge = fetch_judge(bvid, cid, mid, cookie, mix)
        data = fetch_conclusion(bvid, cid, mid, cookie, mix)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0

        model = model_of(data)
        subs = flat_subtitle(model)
        lan = "builtin"
        if not subs:
            subs, lan = fetch_legacy_subs(bvid, cid, cookie, mix)

        chapters = fetch_view_points(bvid, cid, cookie, mix)
        dur = page.get("duration") or v.get("duration") or 0
        cov = (float(subs[-1]["end"]) / float(dur)) if (subs and dur) else 0.0
        ok_subs = bool(subs) and cov >= 0.15
        summary = (model.get("summary") or "").strip()
        inner = data.get("code")

        multi = len(pages) > 1
        root = pick_outdir(args.out, v.get("title", ""), bvid)
        if multi:
            outdir = os.path.join(root, f"P{page.get('page') or 1}")
        else:
            outdir = root
        os.makedirs(outdir, exist_ok=True)
        if multi:
            with open(os.path.join(root, "video.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "bvid": bvid, "title": v.get("title", ""),
                    "pages": [{"page": p.get("page"), "cid": p.get("cid"),
                               "part": p.get("part") or "",
                               "duration": p.get("duration") or 0}
                              for p in pages],
                }, f, ensure_ascii=False, indent=2)
        result = {
            "ok": False, "bvid": bvid, "title": v.get("title", ""),
            "outdir": outdir, "has_summary": False, "has_transcript": False,
            "coverage": round(cov, 3), "judge": judge, "lan": lan,
            "duration": dur, "reason": "",
            "page": page.get("page") or 1,
            "pages": len(pages) or 1,
            "part": page.get("part") or "",
        }

        if inner == 0 and summary:
            path = os.path.join(outdir, "summary.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(render_summary(v, page, model, bvid, subs if ok_subs else []))
            if ok_subs:
                write_srt(subs, os.path.join(outdir, "transcript.srt"))
                with open(os.path.join(outdir, "transcript.txt"), "w", encoding="utf-8") as f:
                    f.write("\n".join(s["content"] for s in subs) + "\n")
                write_ts_txt(subs, os.path.join(outdir, "transcript_ts.txt"))
            result.update(ok=True, has_summary=True, has_transcript=ok_subs,
                          summary_path=path,
                          transcript_path=os.path.join(outdir, "transcript.txt") if ok_subs else "",
                          transcript_ts_path=os.path.join(outdir, "transcript_ts.txt") if ok_subs else "")
            print(f"✅ {v.get('title')}", file=sys.stderr)
            print(f"   官方摘要 {len(summary)} 字 · 提纲 "
                  f"{len(model.get('outline') or [])} 段"
                  + (f" · 字幕 {len(subs)} 句" if ok_subs else "")
                  + (f" · 章节 {len(chapters)} 段" if chapters else ""), file=sys.stderr)
        elif ok_subs:
            write_srt(subs, os.path.join(outdir, "transcript.srt"))
            with open(os.path.join(outdir, "transcript.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(s["content"] for s in subs) + "\n")
            write_ts_txt(subs, os.path.join(outdir, "transcript_ts.txt"))
            with open(os.path.join(outdir, "transcript.md"), "w", encoding="utf-8") as f:
                f.write(render_transcript(v, page, bvid, subs))
            result.update(ok=True, has_transcript=True,
                          transcript_path=os.path.join(outdir, "transcript.txt"),
                          transcript_ts_path=os.path.join(outdir, "transcript_ts.txt"),
                          reason="无官方总结，但有字幕")
            print(f"⚠️  官方没有 AI 总结，取到字幕 {len(subs)} 句（覆盖 {cov*100:.0f}%）",
                  file=sys.stderr)
        else:
            stid = str(data.get("stid", ""))
            if inner == 1 and stid == "0":
                reason = "B站 还没生成（已进队列）"
            elif judge == 0:
                reason = "B站 标记该视频不支持 AI 总结"
            elif subs:
                reason = f"字幕残缺（{len(subs)} 句，覆盖 {cov*100:.0f}%），判定不可用"
            else:
                reason = f"无总结也无字幕（data.code={inner}）"
            result["reason"] = reason
            print(f"⚠️  {v.get('title')}：{reason}", file=sys.stderr)

        chapters_path = ""
        if chapters:
            chapters_path = os.path.join(outdir, "chapters.json")
            with open(chapters_path, "w", encoding="utf-8") as f:
                json.dump({"bvid": bvid, "cid": cid, "items": chapters},
                          f, ensure_ascii=False, indent=2)
            result["chapters"] = len(chapters)
            result["chapters_path"] = chapters_path

        with open(os.path.join(outdir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"video": v, "page": page, "judge": judge,
                       "conclusion": data}, f, ensure_ascii=False, indent=2)
        with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        print(outdir)
        return 0 if result["has_summary"] else 4

    except BiliError as e:
        print(f"❌ {e.msg}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
