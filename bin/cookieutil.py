#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cookieutil.py —— 把「整段 cookie」解析成需要的字段。

支持这些粘贴形态（都来自浏览器 F12 / 插件导出）：
    SESSDATA=xxx; bili_jct=yyy; DedeUserID=123; buvid3=zzz
    Cookie: SESSDATA=xxx; bili_jct=yyy
    多行粘贴（每行一对或一行多对）
    带首尾引号、多余空格、末尾换行

只做提取，不做解码：SESSDATA 里的 %2C 等转义必须原样保留。
"""

from __future__ import annotations

import re

# 取这几个就够了：SESSDATA 决定登录态，bili_jct 只影响写操作，
# DedeUserID/buvid3/buvid4 用来降低 412 风控概率。
KNOWN = ("SESSDATA", "bili_jct", "DedeUserID", "buvid3", "buvid4")


def parse_cookie(raw: str) -> dict[str, str]:
    """返回 {字段名: 值}，只包含 KNOWN 里出现过的键。"""
    if not raw:
        return {}

    text = raw.strip()

    # 去掉包裹的引号（有人会把整个字符串用 " 或 ' 包起来）
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]

    # 去掉 "Cookie:" 前缀（不区分大小写）
    text = re.sub(r"^\s*cookie\s*:\s*", "", text, flags=re.I)

    # 换行、制表符都当分隔符
    text = re.sub(r"[\r\n\t]+", "; ", text)

    found: dict[str, str] = {}
    for part in text.split(";"):
        part = part.strip().strip(",")
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key in KNOWN and value:
            found[key] = value
    return found


def build_header(fields: dict[str, str]) -> str:
    """按固定顺序拼回 Cookie 请求头。"""
    return "; ".join(f"{k}={fields[k]}" for k in KNOWN if fields.get(k))


def summarize(fields: dict[str, str]) -> str:
    """给终端看的一行摘要，不含明文。"""
    if not fields:
        return "未识别到任何字段"
    bits = []
    for k in KNOWN:
        v = fields.get(k)
        if v:
            bits.append(f"{k}({len(v)}字符)")
    return " · ".join(bits)
