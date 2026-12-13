#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""summarize.py —— 把字幕交给 LLM，按预设结构产出总结。

设计要点（针对"写成流水账/分段 N/时间戳未提供"这些问题）：
  1. 结构由 LLM_MODE 决定，不再靠一句自由描述的 style；
  2. 长度按视频时长给预算，3 分钟的视频不会被写成 1000 字；
  3. 时间戳只在原文确实带 [mm:ss] 时才允许出现，禁止写"原文未提供"；
  4. 明令禁止"分段1/第一部分/视频提到"这类占位词与转述壳；
  5. 思考开关与强度可配（LLM_THINKING / LLM_REASONING_EFFORT），
     另有 LLM_EXTRA_BODY 兜底任意厂商的私有字段。

配置（环境变量，由 bili.sh 从 config.sh 导出）：
  LLM_ENABLE LLM_BASE_URL LLM_API_KEY LLM_MODEL
  LLM_MODE brief|notes|narrative|qa
  LLM_STYLE（附加风格要求，可空）
  LLM_TEMPERATURE LLM_MAX_TOKENS LLM_TIMEOUT
  LLM_THINKING auto|on|off
  LLM_REASONING_EFFORT （空/low/high/max）
  LLM_EXTRA_BODY （JSON，原样合并进请求体）
  LLM_DIRECT_MAX_CHARS LLM_CHUNK_CHARS LLM_CHUNK_SUMMARY_CHARS
  LLM_RETRIES

用法：
  summarize.py --in transcript_ts.txt --out summary_llm.md \\
               --title "..." [--duration 171] [--mode brief]

退出码：0 成功 / 6 未配置 / 7 接口或网络错误
"""

from __future__ import annotations

import argparse
import bisect
import http.client
import json
import random
import ssl
import time
import os
import re
import sys
import urllib.error
import urllib.request

# ---------------------------------------------------------------- 预设

COMMON_RULES = """硬性规则（违反任何一条都算失败）：
- 只使用原文出现的信息。原文没有的数字、结论、因果，一律不写；不要补充外部知识。
- 不要出现"视频提到""作者认为""up主表示""原文未提供""（未提供）"这类词。
- 不要出现"分段1""第一部分""开场""结尾"这类占位标题；小标题必须概括实质内容。
- 时间戳只在原文确实带 [mm:ss] 时才写，并且要与内容对得上；原文没有时间戳就完全不要提时间。
- 不要复述原文句子，要提炼；不要写"首先/其次/最后"这种空转连接词。
- 中文表达：避免英语式长定语与从句嵌套；多用动词，少堆抽象名词；长短句交替。
- {length_rule}"""

MODE_BRIEF = """你在为 B 站视频写一张「速读卡」。读者没时间看，只想 30 秒知道讲了什么、值不值得看。
严格按下面三节输出，节标题原样使用，不要加别的小节，不要前言后语：

## 一句话
一句话讲清视频的核心主张，≤40 字，必须有信息量（不要"介绍了…""讲述了…"这种空壳）。

## 讲了什么
条数由视频实际的独立要点决定，通常 3–6 条：
- 要点少的短视频不必凑满 3 条；要点多的长视频最多留 6 条，只取结论性的，细节舍弃。
- 每条一行、≤35 字，按逻辑排序而不是按出场顺序；每条是完整判断，不是关键词堆。

## 值不值得看
一句话：适合谁看、不适合谁看。"""

MODE_NOTES = """你在整理一份可以当资料回看的完整视频笔记。
目标是：没看过视频的人读完这份笔记，不需要再回去找要点。
严格按下面四节输出，节标题原样使用：

## 结论
2–3 句，先把最重要的判断说完，不要用"本文/本视频介绍了"开头。

## 讲了什么
按视频自身的推进顺序，逐段记录所有实质内容，不设条数上限：
- 视频有几个独立论点、步骤、例子，就写几条；不同主题不许合并成一条。
- 每条格式：**加粗小标题**（概括该段实质，不许用"第一部分/分段1/开场"），
  换行后 2–5 句说明，保留数字、工具名与限定条件。
- 每个要点写清论证走向：不只给结论，要说明"因为什么 → 所以什么"，
  以及作者排除了哪些其他解释。
- 类比、案例、反例必须保留，它们是理解论点的抓手；观点内部有三层结构时不要压平。
- 原文带 [mm:ss] 时在条目标注 `[mm:ss]`；没有就不标。
- 视频提到「下期」「后续再讲」这类内容时，单独一条放在本节最后，且不标时间戳；
  开篇罗列的内容目录/路线图不算预告，按原顺序写。
- 视频没有下期或后续内容时，完全不写预告条目；禁止写"未提及""无预告"这类说明。
- 同一件事被反复强调的，合并成一条，并在说明里注明"多次强调"。

## 关键细节
不设条数上限，逐条列出：具体数字、专有名词、命令与参数、版本、价格、
对比结论，以及作者明确否定的做法。

## 适用边界
1–3 句：作者自己承认的局限，或明显的适用前提。"""

MODE_COMMENT = """你在为 B 站视频写一份「评论区复习版」总结。
读者已经看过视频，想快速回忆、查漏补缺。
直接输出正文，第一行固定为：【视频核心梳理】
不要开场说明，不要"以下是总结"之类的话。

版式：
- 用加粗数字标题分点，每点一个独立主题，标题概括该段的核心论点。
- 点数由视频内容决定，通常 3–8 点；不设固定条数，不为凑数拆句。
- 标题下用 1–3 句短段落，或 2–4 条短横线，展开关键概念与推理步骤。
- 视频提到下期或后续内容时，最后单独一点写预告，不标时间戳；
  开篇的内容目录不算预告。
- 没有下期或后续内容时，不写预告这一点，也不要写"未提及"。

内容：
- 保留论证链条：写清"因为什么 → 所以什么"，以及作者如何排除其他解释，不只给结论。
- 保留类比、案例与反例，它们是理解论点的抓手。
- 某个观点内部有三层结构时，保留子结构，不要压平。
- 只写视频里有的内容，不补充外部知识，不替作者下价值判断。
- 作者自己承认的局限可以写。

风格：
- 每句信息密度高，删掉"总结一下""值得注意的是""可以看出"这类导语。
- 用日常语言转述抽象概念，长短句交替。
- 读起来像聪明朋友帮你记的笔记，而不是机器生成的摘要。"""

MODE_NARRATIVE = """把它写成一篇能直接读的短文，不要列表、不要编号小标题。
- 段落数由内容的转折与层次决定（通常 3–6 段），不要为凑段数硬拆或硬并；段间空行。
- 第 1 段直接给核心结论，不要铺垫。
- 中间按"做了什么 → 为什么 → 结果如何"的因果推进，保留具体数字、人名、工具名。
- 最后一段写适用边界或作者的态度。
- 每段 2–4 句，句子之间要有承接，不要一句一个断点。"""

MODE_QA = """把视频整理成自测材料，严格按下面两节输出：

## 问题
题数由视频自身的结构决定，不固定：
- 视频有几个独立论点 / 步骤 / 概念，就出几题；通常 3–10 题。
- 要点少就少出，不要为了凑数把一句话拆成两题；超过 10 个要点时，只保留最关键的 10 个。
- 每题对应视频里一个明确位置，不要出需要外部知识才能答的题。

每条格式：
**Q：**（一个读者真会问的问题，≤30 字）
**A：**（只用原文信息回答，≤60 字）

## 一页速记
条数随内容，1–3 条，每条 ≤30 字，只留最该记住的结论。"""

MODES = {
    "brief": ("速读卡", MODE_BRIEF, 320),
    "notes": ("完整笔记", MODE_NOTES, 0),     # 0 = 不限字数，由视频信息量决定
    "comment": ("评论区复习版", MODE_COMMENT, 500),
    "narrative": ("短文", MODE_NARRATIVE, 800),
    "qa": ("问答卡", MODE_QA, 600),
}

MAP_TMPL = """下面是一个长视频字幕的第 {i}/{n} 段。
请压缩成不超过 {chars} 字的要点：保留具体数字、工具名、结论，以及原文里的 [mm:ss] 时间戳；
不要评论，不要加标题，不要写"这段讲了"。"""

MAP_TMPL_FULL = """下面是一个长视频字幕的第 {i}/{n} 段。
请完整提取这一段的所有要点（不设条数上限）：保留具体数字、工具名、结论、反例与 [mm:ss] 时间戳；
用要点列表输出，不要评论，不要加标题，不要遗漏例子；总长不超过 {chars} 字。"""


# ---------------------------------------------------------------- 配置

def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def cfg_int(name: str, default: int) -> int:
    try:
        return int(float(env(name) or default))
    except ValueError:
        return default


def cfg_float(name: str, default: float) -> float:
    try:
        return float(env(name) or default)
    except ValueError:
        return default


def budget_for(mode: str, duration: float) -> int:
    """字数上限：随视频时长放宽；返回 0 表示不限制（notes 模式）。

    上限只管"最多写多少"，实际写多少由内容决定，提示词里另有要求。
    """
    base = MODES.get(mode, MODES["brief"])[2]
    if base == 0:
        return 0
    if duration <= 0:
        return base

    minutes = duration / 60.0
    # 超过 10 分钟后，上限继续缓慢增长，避免长视频被压成短视频的篇幅
    growth = {
        "brief":     (4, 640),    # 每分钟 +4 字，封顶 640
        "qa":        (6, 1200),
        "narrative": (6, 1400),
    }.get(mode, (4, 900))
    cap = min(growth[1], base + max(0, int((minutes - 10) * growth[0])))

    if mode == "brief":
        return max(180, min(cap, int(minutes * 45)))
    if mode == "qa":
        return max(300, min(cap, int(minutes * 70)))
    if mode == "comment":
        # 评论区可读篇幅：3 分钟约 600 字，长视频封顶 1800
        return max(600, min(1800, int(minutes * 120)))
    return max(350, min(cap, int(minutes * 95)))


# ---------------------------------------------------------------- 请求

TRANSIENT_HTTP = (408, 429, 500, 502, 503, 504)


def http_post(url: str, key: str, body: dict, timeout: int,
              retries: int | None = None) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST",
    )
    if retries is None:
        retries = max(0, cfg_int("LLM_RETRIES", 2))

    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:400]
            if e.code in TRANSIENT_HTTP and attempt < retries:
                delay = 2 * (2 ** attempt) + random.uniform(0, 0.5)
                print(f"   ⚠️ 接口 HTTP {e.code}，{delay:.1f} 秒后重试"
                      f"（{attempt + 1}/{retries}）…", file=sys.stderr)
                time.sleep(delay)
                continue
            raise SystemExit(f"❌ LLM 接口返回 HTTP {e.code}：{detail}")
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                ssl.SSLError, http.client.HTTPException) as e:
            if attempt < retries:
                delay = 2 * (2 ** attempt) + random.uniform(0, 0.5)
                reason = getattr(e, "reason", e)
                print(f"   ⚠️ 网络错误（{reason}），{delay:.1f} 秒后重试"
                      f"（{attempt + 1}/{retries}）…", file=sys.stderr)
                time.sleep(delay)
                continue
            raise SystemExit(f"❌ 连不上 LLM 端点：{getattr(e, 'reason', e)}")
        except json.JSONDecodeError:
            raise SystemExit("❌ LLM 返回的不是 JSON（检查 base_url 是否少了 /v1）")


def request_body(model: str, messages: list, max_tokens: int,
                 temperature: float, thinking: str | None = None) -> dict:
    body: dict = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }

    if thinking is None:
        thinking = env("LLM_THINKING", "auto") or "auto"
    thinking = thinking.lower()
    effort = env("LLM_REASONING_EFFORT").lower()

    if thinking == "off":
        # DeepSeek: {"thinking": {"type": "disabled"}}
        body["thinking"] = {"type": "disabled"}
    elif thinking == "on":
        body["thinking"] = {"type": "enabled"}
        if effort:
            body["reasoning_effort"] = effort
    else:                       # auto：什么都不发，跟随模型默认
        if effort:
            body["reasoning_effort"] = effort

    # 思考模式下 DeepSeek 会忽略 temperature；这里仍然发送，
    # 因为非思考模式 / 其他厂商需要它，发送不会报错。
    body["temperature"] = temperature

    # 厂商私有字段兜底（例如 {"enable_thinking": true} / {"thinking_budget": 4096}）
    extra = env("LLM_EXTRA_BODY")
    if extra:
        try:
            extra_obj = json.loads(extra)
        except json.JSONDecodeError:
            raise SystemExit("❌ LLM_EXTRA_BODY 不是合法 JSON")
        if isinstance(extra_obj, dict):
            body.update(extra_obj)

    return body


def reply_text(data: dict) -> tuple[str, dict]:
    try:
        choice = data["choices"][0]
        text = (choice.get("message") or {}).get("content") or ""
    except (KeyError, IndexError, TypeError):
        raise SystemExit("❌ LLM 返回结构异常：" + json.dumps(data, ensure_ascii=False)[:300])
    return text.strip(), (data.get("usage") or {})


def chat(messages: list, max_tokens: int, temperature: float) -> str:
    base = env("LLM_BASE_URL")
    key = env("LLM_API_KEY")
    model = env("LLM_MODEL")
    if not (base and model):
        raise SystemExit("❌ LLM 未配置：请在 config.sh 填 LLM_BASE_URL / LLM_MODEL（以及 LLM_API_KEY）")

    thinking = (env("LLM_THINKING", "auto") or "auto").lower()
    body = request_body(model, messages, max_tokens, temperature)
    data = http_post(base.rstrip("/") + "/chat/completions", key, body,
                     cfg_int("LLM_TIMEOUT", 300))
    text, usage = reply_text(data)

    if not text and thinking != "off":
        # 思考吃光输出预算时正文会是空的：关掉思考再试一次
        print("   ⚠️ 模型返回空内容（思考可能占满预算），关闭思考重试一次…",
              file=sys.stderr)
        body = request_body(model, messages, max_tokens, temperature,
                            thinking="off")
        data = http_post(base.rstrip("/") + "/chat/completions", key, body,
                         cfg_int("LLM_TIMEOUT", 300))
        text, usage = reply_text(data)

    if not text:
        hint = "已尝试关闭思考，仍为空。" if thinking != "off" else "请检查 max_tokens 或模型状态。"
        raise SystemExit(
            "❌ 模型返回空内容"
            f"（completion_tokens={usage.get('completion_tokens')}，"
            f"reasoning_tokens={usage.get('completion_tokens_details', {}).get('reasoning_tokens')}）。"
            + hint)
    return text


# ---------------------------------------------------------------- 主流程

def split_chunks(text: str, size: int) -> list[str]:
    chunks, buf, cur = [], [], 0
    for line in text.splitlines(True):
        if cur + len(line) > size and buf:
            chunks.append("".join(buf))
            buf, cur = [line], len(line)
        else:
            buf.append(line)
            cur += len(line)
    if buf:
        chunks.append("".join(buf))
    return chunks


def fmt_chapter_ts(sec) -> str:
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_ts(line: str):
    """从 [mm:ss] / [h:mm:ss] 行首取秒数；没有返回 None。"""
    m = re.match(r"^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]", line)
    if not m:
        return None
    a, b, c = m.groups()
    if c is None:
        return int(a) * 60 + int(b)
    return int(a) * 3600 + int(b) * 60 + int(c)


def chapter_segments(text: str, chapters: list[dict]) -> list[dict]:
    """按章节时间范围把带时间戳的字幕切成段；切不了就返回空列表。"""
    if not chapters or len(chapters) < 2:
        return []
    starts = [int(c.get("from") or 0) for c in chapters]
    if any(b <= a for a, b in zip(starts, starts[1:])):
        return []
    buckets = [[] for _ in chapters]
    ts_lines = 0
    body_lines = 0
    for ln in text.splitlines(True):
        if not ln.strip():
            continue
        body_lines += 1
        ts = parse_ts(ln)
        if ts is None:
            buckets[-1].append(ln)          # 无时间戳的行归入上一段
            continue
        ts_lines += 1
        idx = bisect.bisect_right(starts, ts) - 1
        idx = max(0, min(idx, len(chapters) - 1))
        buckets[idx].append(ln)
    if not body_lines or ts_lines * 2 < body_lines:
        return []

    segs = []
    for ch, buf in zip(chapters, buckets):
        body = "".join(buf).strip()
        if body:
            segs.append({"title": ch["title"], "from": ch.get("from") or 0,
                         "to": ch.get("to") or 0, "text": body})
    # 太短的碎段并进前一段，避免一章一句话也单独调用
    merged = []
    for seg in segs:
        if merged and len(seg["text"]) < 200:
            merged[-1]["text"] += "\n" + seg["text"]
            merged[-1]["to"] = seg["to"] or merged[-1]["to"]
        else:
            merged.append(seg)
    return merged if len(merged) >= 2 else []


def load_chapters(path: str) -> list[dict]:
    if not path or not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("items") if isinstance(data, dict) else data
    out = []
    for it in items or []:
        title = (it.get("title") or "").strip()
        if title:
            out.append({"from": it.get("from") or 0,
                        "to": it.get("to") or 0, "title": title})
    return out


def scale_hint(mode: str, duration: float) -> str:
    """把"条数随内容"再叠加一层时长约束，避免短视频被写成清单。"""
    if not duration:
        return ""
    minutes = duration / 60.0
    if mode == "brief":
        if minutes <= 5:
            return "本视频不足 5 分钟：「讲了什么」最多 4 条，能少不多，不要凑数。"
        if minutes <= 20:
            return "本视频约 %d 分钟：「讲了什么」取 3–5 条。" % int(minutes)
        return "本视频较长：「讲了什么」可用到 6 条，但只保留结论性的。"
    if mode == "qa":
        if minutes <= 10:
            return "本视频不足 10 分钟：问题控制在 3–6 个，能少不多。"
        return "本视频约 %d 分钟：问题可用到 10 个，按独立要点出题。" % int(minutes)
    if mode == "narrative":
        return "本视频约 %d 分钟：段落数 3–5 段。" % int(minutes) if minutes <= 10 \
            else "本视频较长：段落数 3–6 段，按转折自然分段。"
    return ""


def build_system(mode: str, budget: int, extra_style: str,
                 duration: float = 0, has_chapters: bool = False) -> str:
    _, spec, _ = MODES.get(mode, MODES["brief"])
    if budget:
        length_rule = f"总长度不得超过 {budget} 字（中文字符计）。"
    else:
        length_rule = ("本模式不设字数上限：按视频实际信息量写，完整覆盖每个要点、"
                       "数字、结论与例子，宁可长也不许漏；但要用自己的话提炼，"
                       "不要整句照抄字幕。")
    parts = [spec, COMMON_RULES.format(length_rule=length_rule)]
    hint = scale_hint(mode, duration)
    if hint:
        parts.append(hint)
    if has_chapters:
        parts.append("本次提供了视频自带章节：按章节顺序组织内容；章节标题可以改写得更具体，"
                     "但不要合并、重排或丢弃章节；章节与字幕冲突时，以字幕为准。")
    if extra_style:
        parts.append("额外的风格要求（在不违反上面硬性规则的前提下执行）：" + extra_style)
    return "\n\n".join(parts)


def summarize(text: str, title: str, duration: float, mode: str,
              style: str, chapters: list[dict] | None = None) -> str:
    budget = budget_for(mode, duration)
    raw_chapters = chapters or []
    prompt_chapters = raw_chapters if mode in ("notes", "comment", "narrative") else []
    system = build_system(mode, budget, style, duration,
                          has_chapters=bool(prompt_chapters))
    temperature = cfg_float("LLM_TEMPERATURE", 0.3)
    max_tokens = cfg_int("LLM_MAX_TOKENS", 4096)
    direct_max = cfg_int("LLM_DIRECT_MAX_CHARS", 60000)
    chunk_chars = cfg_int("LLM_CHUNK_CHARS", 6000)
    chunk_sum = cfg_int("LLM_CHUNK_SUMMARY_CHARS", 400)
    if mode == "notes":
        chunk_sum = max(chunk_sum, 900)

    head = f"视频标题：{title}\n"
    if duration:
        head += f"视频时长：{int(duration // 60)} 分 {int(duration % 60)} 秒\n"
    if prompt_chapters:
        lines = [f"[{fmt_chapter_ts(c['from'])}–{fmt_chapter_ts(c['to'])}] {c['title']}"
                 for c in prompt_chapters]
        head += ("视频自带章节（站方或UP主标注，仅作结构参考）：\n"
                 + "\n".join(lines) + "\n")

    # 直读优先：字数在阈值内就一次生成，保住全局结构；超过才分块
    if len(text) <= direct_max:
        if len(text) > chunk_chars:
            print(f"   文本 {len(text)} 字，直读一次生成…", file=sys.stderr)
        return chat([
            {"role": "system", "content": system},
            {"role": "user", "content": head + "\n字幕原文：\n" + text},
        ], max_tokens, temperature)

    segs = chapter_segments(text, raw_chapters)
    if segs and len(text) > direct_max:
        units = []
        for seg in segs:
            for sub in split_chunks(seg["text"], chunk_chars):
                units.append((seg, sub))
        print(f"   文本 {len(text)} 字，按 {len(segs)} 章分 {len(units)} 段压缩后合并…",
              file=sys.stderr)
        parts = []
        for i, (seg, sub) in enumerate(units, 1):
            print(f"   段 {i}/{len(units)} · {seg['title']}", file=sys.stderr)
            label = (f"本章为「{seg['title']}」"
                     f"（{fmt_chapter_ts(seg['from'])}–{fmt_chapter_ts(seg['to'])}）。\n")
            parts.append(chat([
                {"role": "system", "content": "你是视频字幕的压缩器，只做提炼，不评论。"},
                {"role": "user", "content": label +
                 (MAP_TMPL_FULL if mode == "notes" else MAP_TMPL).format(
                     i=i, n=len(units), chars=chunk_sum) + "\n\n" + sub},
            ], max_tokens, temperature))
        outline = "\n".join(
            f"{k}. {c['title']}（{fmt_chapter_ts(c['from'])}–{fmt_chapter_ts(c['to'])}）"
            for k, c in enumerate(segs, 1))
        merged = "\n\n---\n\n".join(parts)
        return chat([
            {"role": "system", "content": system},
            {"role": "user", "content": head + "以下是按视频章节顺序压缩的分段要点。\n"
                                            "章节结构：\n" + outline +
                                            "\n\n请按章节顺序合并成一份最终笔记："
                                            "保留章节层次，去掉重复，保持原有顺序与时间戳：\n\n"
                                            + merged},
        ], max_tokens, temperature)

    chunks = split_chunks(text, chunk_chars)
    if len(chunks) > 1:
        print(f"   文本 {len(text)} 字，分 {len(chunks)} 块压缩后合并…", file=sys.stderr)
        parts = []
        for i, ch in enumerate(chunks, 1):
            print(f"   块 {i}/{len(chunks)}…", file=sys.stderr)
            parts.append(chat([
                {"role": "system", "content": "你是视频字幕的压缩器，只做提炼，不评论。"},
                {"role": "user", "content": (MAP_TMPL_FULL if mode == "notes" else MAP_TMPL).format(
                    i=i, n=len(chunks), chars=chunk_sum) + "\n\n" + ch},
            ], max_tokens, temperature))
        merged = "\n\n---\n\n".join(parts)
        return chat([
            {"role": "system", "content": system},
            {"role": "user", "content": head + "以下是按时间顺序压缩的分段要点，"
                                            "请合并成一份最终笔记，去掉重复，保持原有顺序与时间戳：\n\n" + merged},
        ], max_tokens, temperature)

    return chat([
        {"role": "system", "content": system},
        {"role": "user", "content": head + "\n字幕原文：\n" + text},
    ], max_tokens, temperature)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--duration", type=float, default=0)
    ap.add_argument("--mode", default="")
    ap.add_argument("--chapters", default="")
    args = ap.parse_args()

    if env("LLM_ENABLE", "1") != "1":
        raise SystemExit("❌ config.sh 里 LLM_ENABLE=0，已跳过 LLM 总结")

    if not os.path.exists(args.src):
        raise SystemExit(f"❌ 输入文件不存在：{args.src}")
    text = open(args.src, encoding="utf-8").read().strip()
    if not text:
        raise SystemExit("❌ 输入为空")

    mode = (args.mode or env("LLM_MODE", "brief") or "brief").lower()
    if mode not in MODES:
        raise SystemExit(f"❌ 未知模式 {mode}，可选：{', '.join(MODES)}")

    # transcript_ts.txt / transcript.txt 都是纯文本，去掉可能带上的元信息行
    body = "\n".join(l for l in text.splitlines()
                     if not re.match(r"^(- \*\*|# |>\s|## )", l)).strip() or text

    budget = budget_for(mode, args.duration)
    cap = f"≤{budget} 字" if budget else "不限字数，按视频信息量完整记录"
    print(f"   模式：{MODES[mode][0]} · {cap}", file=sys.stderr)
    print("   调用 LLM…", file=sys.stderr)
    out = summarize(body, args.title or os.path.basename(args.dst),
                    args.duration, mode, env("LLM_STYLE"),
                    load_chapters(args.chapters))

    os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
    with open(args.dst, "w", encoding="utf-8") as f:
        if args.title:
            f.write(f"# {args.title}\n\n")
        f.write(out.rstrip() + "\n")
    print(f"✅ {args.dst}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
