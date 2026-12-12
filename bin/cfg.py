#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cfg.py —— config.sh 的读写与交互编辑。

为什么不直接在 bash 里 sed：
  - 值里可能有引号、$、反引号，直接拼字符串容易写坏配置；
  - 交互菜单需要脱敏显示，bash 处理起来更啰嗦。

子命令：
  list                     列出所有键（私密值脱敏）
  get KEY                  取一个值（原样，不做脱敏）
  set KEY VALUE            写一个值
  set KEY --stdin          从标准输入读一行作为值（避免密钥出现在 ps 里）
  menu                     交互式修改（数字选择 → 输入新值）
  check                    检查必填项，输出缺失清单
  status OUTDIR            读 OUTDIR/result.json，输出 shell 可 eval 的 KEY=value

所有写操作都只改 `KEY="..."` 这一行，注释与顺序原样保留。
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(HERE)
CONFIG = os.path.join(PROJECT_DIR, "config.sh")

sys.path.insert(0, HERE)
from cookieutil import KNOWN, build_header, parse_cookie, summarize as cookie_summary  # noqa: E402

# (键, 中文名, 类型)  —— 顺序即菜单顺序
SPEC = [
    # 路径
    ("OUTPUT_DIR", "产物根目录", "str"),
    ("CACHE_DIR", "缓存目录", "str"),
    # 凭据
    ("BILI_COOKIE", "B站 Cookie（整段粘贴，自动截取）", "secret"),
    ("BILI_SESSDATA", "B站 SESSDATA（登录态，必需）", "secret"),
    ("BILI_BILI_JCT", "B站 bili_jct（只读可空）", "secret"),
    ("BILI_DEDEUSERID", "B站 DedeUserID", "str"),
    ("BILI_BUVID3", "B站 buvid3（降风控）", "str"),
    ("BILI_BUVID4", "B站 buvid4", "str"),
    ("BILI_RETRIES", "B站接口重试次数", "int"),
    # LLM
    ("LLM_ENABLE", "启用 LLM 总结（1/0）", "bool"),
    ("LLM_BASE_URL", "LLM 接口地址", "str"),
    ("LLM_API_KEY", "LLM API Key", "secret"),
    ("LLM_MODEL", "LLM 模型名", "str"),
    ("LLM_TEMPERATURE", "LLM 温度", "str"),
    ("LLM_MAX_TOKENS", "LLM 最大 token", "int"),
    ("LLM_TIMEOUT", "LLM 超时（秒）", "int"),
    ("LLM_RETRIES", "网络错误重试次数", "int"),
    ("LLM_ON_OFFICIAL", "官方总结后是否再跑 LLM ask/always/never", "str"),
    ("LLM_MODE", "输出结构 brief/notes/comment/narrative/qa", "str"),
    ("LLM_STYLE", "附加风格要求（可空）", "str"),
    ("LLM_THINKING", "思考开关 auto/on/off", "str"),
    ("LLM_REASONING_EFFORT", "思考强度 low/high/max", "str"),
    ("LLM_EXTRA_BODY", "厂商私有字段（JSON）", "str"),
    ("LLM_DIRECT_MAX_CHARS", "直读阈值（字，超过才分块）", "int"),
    ("LLM_CHUNK_CHARS", "长文分块字符数", "int"),
    ("LLM_CHUNK_SUMMARY_CHARS", "每块摘要字数", "int"),
    # ASR
    ("ASR_ENABLE", "启用 ASR（1/0）", "bool"),
    ("ASR_ENGINE", "ASR 引擎（local/cloud）", "str"),
    ("ASR_LANG", "识别语言", "str"),
    ("ASR_BIN", "whisper 可执行文件路径", "str"),
    ("ASR_MODEL_PATH", "whisper 模型路径", "str"),
    ("ASR_CMD", "ASR 自定义命令模板", "str"),
    ("ASR_BASE_URL", "云端 ASR 地址", "str"),
    ("ASR_API_KEY", "云端 ASR Key", "secret"),
    ("ASR_MODEL", "云端 ASR 模型", "str"),
    ("ASR_TIMEOUT", "ASR 超时（秒）", "int"),
    # 行为
    ("AUTO_ASR", "无字幕时自动转写（1/0）", "bool"),
    ("KEEP_AUDIO", "保留 16k 音频（1/0）", "bool"),
    ("VERBOSE", "调试输出（1/0）", "bool"),
]

LABEL = {k: (label, typ) for k, label, typ in SPEC}
TYPE = {k: typ for k, _, typ in SPEC}

LINE_RE = re.compile(r'^([A-Z_][A-Z0-9_]*)=(.*)$')


# ---------------------------------------------------------------- 读写

def _unquote(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        body = raw[1:-1]
        out, i = [], 0
        while i < len(body):
            c = body[i]
            if c == "\\" and i + 1 < len(body):
                nxt = body[i + 1]
                out.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                i += 2
                continue
            out.append(c)
            i += 1
        return "".join(out)
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1]
    return raw


def _quote(value: str) -> str:
    return '"' + (value.replace("\\", "\\\\")
                        .replace('"', '\\"')
                        .replace("$", "\\$")
                        .replace("`", "\\`")) + '"'


def read_config() -> dict:
    data = {}
    if not os.path.exists(CONFIG):
        return data
    with open(CONFIG, encoding="utf-8") as f:
        for line in f:
            m = LINE_RE.match(line.rstrip("\n"))
            if m:
                data[m.group(1)] = _unquote(m.group(2))
    return data


def write_config(updates: dict) -> list[str]:
    """只替换值，保留注释与顺序。返回实际改动的键。"""
    if not os.path.exists(CONFIG):
        sys.exit(f"找不到 {CONFIG}，先运行 ./bili.sh 生成")
    with open(CONFIG, encoding="utf-8") as f:
        lines = f.readlines()
    done = set()
    for i, line in enumerate(lines):
        m = LINE_RE.match(line.rstrip("\n"))
        if not m:
            continue
        key = m.group(1)
        if key in updates:
            lines[i] = f"{key}={_quote(updates[key])}\n"
            done.add(key)
    missing = [k for k in updates if k not in done]
    if missing:
        sys.exit("配置模板里没有这些键，无法写入：" + ", ".join(missing))
    with open(CONFIG, "w", encoding="utf-8") as f:
        f.writelines(lines)
    try:
        os.chmod(CONFIG, 0o600)
    except OSError:
        pass          # 共享存储（FUSE）上权限位可能无效，忽略
    return sorted(done)


# ---------------------------------------------------------------- 展示

def cleared_fields() -> dict:
    """分字段对应的 config 键（BILI_SESSDATA / BILI_BILI_JCT …），全部置空。"""
    return {"BILI_" + k.upper(): "" for k in KNOWN}


def cookie_fields(cfg: dict | None = None) -> dict:
    """整段 cookie 优先；没有才用分字段。"""
    cfg = cfg if cfg is not None else read_config()
    raw = cfg.get("BILI_COOKIE", "")
    if raw:
        return parse_cookie(raw)
    return {k: cfg.get(k, "") for k in KNOWN if cfg.get(k, "")}


def mask(value: str, typ: str) -> str:
    if not value:
        return "（空）"
    if typ == "secret":
        return "****" if len(value) <= 10 else value[:6] + "…" + value[-4:]
    return value if len(value) <= 40 else value[:34] + "…"


def cmd_list() -> int:
    cfg = read_config()
    width = max(len(k) for k, _, _ in SPEC)
    for key, label, typ in SPEC:
        print(f"{key:<{width}}  {mask(cfg.get(key, ''), typ):<28}  {label}")
    print()
    print("已识别凭据：" + cookie_summary(cookie_fields(cfg)))
    return 0


def cmd_get(key: str) -> int:
    if key not in TYPE:
        sys.exit(f"未知键：{key}")
    print(read_config().get(key, ""))
    return 0


def cmd_set(key: str, value: str | None) -> int:
    if key not in TYPE:
        sys.exit(f"未知键：{key}")
    if value == "--stdin":
        value = sys.stdin.readline().rstrip("\n")
    if value is None:
        sys.exit("用法：cfg.py set KEY VALUE | cfg.py set KEY --stdin")
    if key == "BILI_COOKIE":
        fields = parse_cookie(value)
        if "SESSDATA" not in fields:
            sys.exit("❌ 这段 cookie 里没有 SESSDATA，未保存")
        updates = {"BILI_COOKIE": build_header(fields)}
        updates.update(cleared_fields())
        changed = write_config(updates)
        print(f"✅ 已保存整段 cookie，识别到：{cookie_summary(fields)}")
        print(f"   已更新：{', '.join(changed)}")
        return 0

    changed = write_config({key: value})
    print(f"✅ 已写入 {', '.join(changed)}")
    return 0


def cmd_check() -> int:
    cfg = read_config()
    fields = cookie_fields(cfg)
    ok = True

    if not fields.get("SESSDATA"):
        print("缺少登录凭据：BILI_COOKIE（整段粘贴）或 BILI_SESSDATA")
        ok = False

    if cfg.get("LLM_ENABLE", "0").strip() == "1":
        for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
            if not cfg.get(k, "").strip():
                print(f"缺少 {k}：{LABEL[k][0]}")
                ok = False

    if cfg.get("ASR_ENABLE", "0").strip() == "1":
        if not cfg.get("ASR_ENGINE", "").strip():
            print("缺少 ASR_ENGINE（local / cloud）")
            ok = False

    if ok:
        print("✅ 必填项齐全")
        print("   凭据：" + cookie_summary(fields))
        return 0
    return 1


def cmd_status(outdir: str) -> int:
    path = os.path.join(outdir, "result.json")
    if not os.path.exists(path):
        print("OK=0")
        print("REASON='没有 result.json'")
        return 0
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    for k, v in d.items():
        if isinstance(v, bool):
            v = "1" if v else "0"
        print(f"{k.upper()}={shlex.quote(str(v))}")
    return 0


# ---------------------------------------------------------------- 交互

SECRET_PROMPT = "输入新值（不回显，直接回车=保持不变）："


def ask_value(key: str, current: str) -> str | None:
    """返回新值；None 表示不改。"""
    label, typ = LABEL[key]
    print()
    print(f"  {key} —— {label}")
    print(f"  当前：{mask(current, typ)}")
    if typ == "secret":
        import getpass
        val = getpass.getpass(SECRET_PROMPT)
    else:
        hint = "（1/0）" if typ == "bool" else ""
        val = input(f"  新值{hint}，直接回车不改：").strip()
    if val == "":
        print("  保持不变")
        return None
    if typ == "bool" and val not in ("0", "1"):
        print("  ⚠️ 只接受 1 或 0，已忽略")
        return None
    if typ == "int" and not val.isdigit():
        print("  ⚠️ 需要整数，已忽略")
        return None
    if key == "BILI_COOKIE" and "SESSDATA" not in parse_cookie(val):
        print("  ⚠️ 没识别到 SESSDATA，检查是否粘全（漏了分号或引号）")
        return None
    if key == "LLM_ON_OFFICIAL" and val not in ("ask", "always", "never"):
        print("  ⚠️ 只能是 ask / always / never，已忽略")
        return None
    if key == "LLM_MODE" and val not in ("brief", "notes", "comment", "narrative", "qa"):
        print("  ⚠️ 只能是 brief / notes / comment / narrative / qa，已忽略")
        return None
    if key == "LLM_THINKING" and val not in ("auto", "on", "off"):
        print("  ⚠️ 只能是 auto / on / off，已忽略")
        return None
    if key == "LLM_REASONING_EFFORT" and val not in ("low", "high", "max"):
        print("  ⚠️ 只能是 low / high / max（留空=不发），已忽略")
        return None
    if key == "ASR_ENGINE" and val not in ("local", "cloud"):
        print("  ⚠️ 只能是 local 或 cloud，已忽略")
        return None
    if key == "LLM_BASE_URL" and not val.startswith(("http://", "https://")):
        print("  ⚠️ 需要 http(s):// 开头，已忽略")
        return None
    return val


def cmd_menu() -> int:
    while True:
        cfg = read_config()
        print()
        print("=" * 68)
        print("  修改配置（config.sh）")
        print("=" * 68)
        for i, (key, label, typ) in enumerate(SPEC, 1):
            print(f"  {i:>2}) {label:<28} {mask(cfg.get(key, ''), typ)}")
        print("   0) 返回")
        choice = input("\n选择编号：").strip()
        if choice in ("", "0", "q"):
            return 0
        if not choice.isdigit() or not (1 <= int(choice) <= len(SPEC)):
            print("无效编号")
            continue
        key = SPEC[int(choice) - 1][0]
        new = ask_value(key, cfg.get(key, ""))
        if new is not None:
            if key == "BILI_COOKIE":
                fields = parse_cookie(new)
                if "SESSDATA" not in fields:
                    print("  ⚠️ 这段内容里没有 SESSDATA，未保存")
                    continue
                updates = {"BILI_COOKIE": build_header(fields)}
                updates.update(cleared_fields())
                write_config(updates)
                print(f"  ✅ 已保存，识别到：{cookie_summary(fields)}")
                print("     分字段已自动清空（避免两处不一致）")
                continue
            write_config({key: new})
            print("  ✅ 已保存到 config.sh")
            if key in ("LLM_ENABLE", "ASR_ENABLE"):
                cmd_check()


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 0
    cmd = argv[1]
    if cmd == "list":
        return cmd_list()
    if cmd == "get" and len(argv) >= 3:
        return cmd_get(argv[2])
    if cmd == "set" and len(argv) >= 3:
        return cmd_set(argv[2], argv[3] if len(argv) >= 4 else None)
    if cmd == "menu":
        return cmd_menu()
    if cmd == "check":
        return cmd_check()
    if cmd == "status" and len(argv) >= 3:
        return cmd_status(argv[2])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
