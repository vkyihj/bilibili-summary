#!/usr/bin/env bash
# =============================================================================
#  regress.sh —— 回归测试（纯 bash + Python 标准库，不联网、不读真实 config.sh）
#
#  用法：
#    bash tests/regress.sh
#
#  做法：在临时目录里复制一份 bili.sh + cfg.py / report.py，用 tests/stubs/
#  里的 bili_api.py / summarize.py 替身代替网络与 LLM。真实配置和 videos/
#  不会被读写。
# =============================================================================
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-python3}"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/bili-regress.XXXXXX")" || exit 1
trap 'rm -rf "$TMP_ROOT"' EXIT

PASS=0
FAIL=0
FAILED=()
CASE_OUT="$TMP_ROOT/case.out"
CASE_ERR="$TMP_ROOT/case.err"
CASE_RC=0

pass() { PASS=$((PASS + 1)); printf '  ✅ %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); FAILED+=("$1"); printf '  ❌ %s%s\n' "$1" "${2:+ — $2}"; }
section() { printf '\n== %s ==\n' "$1"; }

expect_rc() {  # name want got
  if [ "$3" -eq "$2" ]; then
    pass "$1"
  else
    fail "$1" "退出码 $3，预期 $2（stderr: $(head -c 200 "$CASE_ERR" | tr '\n' ' ')）"
  fi
}

json_check() {  # name file "python code"（可访问 d / r）
  local name="$1" file="$2" code="$3" err
  if err="$("$PY" - "$file" <<PY 2>&1
import json, os, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
r = d.get("results", [])
$code
PY
)"; then
    pass "$name"
  else
    fail "$name" "JSON 断言失败：$(printf '%s' "$err" | tail -2 | tr '\n' ' ')"
  fi
}

set_cfg() {  # sandbox key value
  "$PY" "$1/bin/cfg.py" set "$2" "$3" >/dev/null || {
    echo "set_cfg 失败：$2" >&2
    exit 1
  }
}

new_sandbox() {  # name → 打印 sandbox 路径
  local name="$1"
  local sb="$TMP_ROOT/$name"
  mkdir -p "$sb/bin"
  cp "$ROOT/bili.sh" "$sb/bili.sh"
  cp "$ROOT/config.example.sh" "$sb/config.example.sh"
  cp "$ROOT/config.example.sh" "$sb/config.sh"
  cp "$ROOT/bin/cfg.py" "$ROOT/bin/cookieutil.py" "$ROOT/bin/report.py" "$sb/bin/"
  cp "$ROOT/tests/stubs/bili_api.py" "$ROOT/tests/stubs/summarize.py" "$sb/bin/"
  set_cfg "$sb" BILI_SESSDATA test-sess
  set_cfg "$sb" BILI_RETRIES 0
  set_cfg "$sb" LLM_ENABLE 1
  set_cfg "$sb" LLM_BASE_URL http://127.0.0.1:9/v1
  set_cfg "$sb" LLM_API_KEY test-key
  set_cfg "$sb" LLM_MODEL test-model
  set_cfg "$sb" LLM_RETRIES 0
  set_cfg "$sb" LLM_MAX_TOKENS 256
  set_cfg "$sb" LLM_TIMEOUT 5
  set_cfg "$sb" LLM_ON_OFFICIAL ask
  set_cfg "$sb" LLM_MODE brief
  set_cfg "$sb" ASR_ENABLE 0
  printf '%s\n' "$sb"
}

run_bili() {  # sandbox args...
  local sb="$1"; shift
  bash "$sb/bili.sh" "$@" >"$CASE_OUT" 2>"$CASE_ERR"
  CASE_RC=$?
}

run_pty() {  # sandbox input-string args...
  local sb="$1" input="$2"; shift 2
  "$PY" "$ROOT/tests/pty_drive.py" --input "$input" \
    --stdout "$CASE_OUT" --stderr "$CASE_ERR" --timeout 30 -- \
    bash "$sb/bili.sh" "$@"
  CASE_RC=$?
}

# ---------------------------------------------------------------- 1. 参数校验

section "参数校验（退出码 2）"
sb="$(new_sandbox args)"

check_arg() {
  local name="$1"; shift
  run_bili "$sb" "$@"
  expect_rc "$name" 2 "$CASE_RC"
}
check_arg "--page 0" BV1TEST00001 --page 0
check_arg "--page 用于批量" BV1TEST00001 BV1TEST00002 --page 1
check_arg "--all-p 与 --pages 互斥" BV1TEST00001 --all-p --pages 1
check_arg "未知 --mode" BV1TEST00001 --mode bogus
check_arg "--retries 非数字" BV1TEST00001 --retries x
check_arg "--jobs 超范围" BV1TEST00001 --jobs 5
check_arg "--page 缺值" BV1TEST00001 --page
check_arg "--mode 缺值" BV1TEST00001 --mode

# ---------------------------------------------------------------- 2. ask 默认值

section "ask 默认值"
ask_def="$(sed -n '/^ask() {/,/^}/p' "$ROOT/bili.sh")"
if [ -z "$ask_def" ]; then
  fail "提取 ask 函数"
else
  eval "$ask_def"
  check_ask() {  # name input def want_rc
    local name="$1" input="$2" def="$3" want="$4" rc
    printf '%s' "$input" | ask "probe " "$def" >/dev/null 2>&1
    rc=$?
    expect_rc "$name" "$want" "$rc"
  }
  check_ask "[y/N] 回车=否" $'\n' n 1
  check_ask "[Y/n] 回车=是" $'\n' y 0
  check_ask "[y/N] 输入 y=是" $'y\n' n 0
  check_ask "[Y/n] 输入 n=否" $'n\n' y 1
  check_ask "[y/N] 输入 yes=是" $'yes\n' n 0
  check_ask "EOF=否" "" n 1
fi

# ---------------------------------------------------------------- 3. --json 结构

section "--json 结构与单条成功"
sb="$(new_sandbox json_ok)"
run_bili "$sb" BV1TEST00001 --no-llm --mode notes --json
expect_rc "单条 --json 退出码 0" 0 "$CASE_RC"
json_check "单条 --json 顶层与结果字段" "$CASE_OUT" '
assert {"ok", "generated_at", "mode", "count", "results"}.issubset(d.keys())
assert d["ok"] is True and d["mode"] == "notes" and d["count"] == 1
item = r[0]
assert item["target"] == "BV1TEST00001"
assert item["ok"] is True and item["exit"] == 0
assert item["bvid"] == "BV1TEST00001" and item["title"]
assert item["page"] == 1 and item["pages"] == 1
assert item["has_summary"] is True and item["has_transcript"] is True
assert item["outdir"] and item["summary_path"].endswith("summary.md")
assert item["transcript_ts_path"].endswith("transcript_ts.txt")
assert item["llm_path"] == ""
assert isinstance(item["elapsed_sec"], int)
assert len(r) == 1
'

section "--llm 成功与模式传递"
sb="$(new_sandbox llm_ok)"
marker="$sb/marker.jsonl"
export FAKE_LLM_MARKER="$marker"
run_bili "$sb" BV1TEST00001 --llm --mode notes --json
unset FAKE_LLM_MARKER
expect_rc "--llm --json 退出码 0" 0 "$CASE_RC"
if [ -f "$marker" ] && [ "$(grep -c . "$marker")" -eq 1 ]; then
  pass "LLM 只调用一次"
else
  fail "LLM 只调用一次" "marker 行数=$(grep -c . "$marker" 2>/dev/null || echo 0)"
fi
json_check "--llm 的 llm_path 与 mode" "$CASE_OUT" '
assert d["ok"] is True and d["mode"] == "notes"
assert r[0]["llm_path"].endswith("summary_llm_notes.md")
assert os.path.exists(r[0]["llm_path"])
'
if [ -f "$marker" ] && grep -q '"mode": "notes"' "$marker"; then
  pass "模式传给 summarize.py"
else
  fail "模式传给 summarize.py"
fi

section "LLM 失败退出码"
sb="$(new_sandbox llm_fail)"
export FAKE_LLM_FAIL=1
run_bili "$sb" BV1TEST00001 --llm --json
unset FAKE_LLM_FAIL
expect_rc "--llm 失败退出码 1" 1 "$CASE_RC"
json_check "--llm 失败写入 --json" "$CASE_OUT" '
assert d["ok"] is False and d["count"] == 1
assert r[0]["ok"] is False and r[0]["exit"] == 1
assert r[0]["llm_path"] == ""
'

section "B站接口失败退出码"
sb="$(new_sandbox api_fail)"
run_bili "$sb" BV1FAIL00005 --no-llm --json
expect_rc "接口错误 5 透传" 5 "$CASE_RC"
json_check "接口错误 5 的 --json" "$CASE_OUT" '
assert d["ok"] is False and r[0]["ok"] is False and r[0]["exit"] == 5
'
run_bili "$sb" BV1BAD00002 --no-llm --json
expect_rc "视频不存在 2 透传" 2 "$CASE_RC"
json_check "视频不存在 2 的 --json" "$CASE_OUT" '
assert d["ok"] is False and r[0]["ok"] is False and r[0]["exit"] == 2
'

# ---------------------------------------------------------------- 4. 批量分P展开失败

section "批量分P展开失败"
sb="$(new_sandbox expand)"
run_bili "$sb" BV1TEST00001 BV1BAD00002 --pages all --no-llm --json
expect_rc "展开失败（串行）退出码 1" 1 "$CASE_RC"
json_check "展开失败（串行）结果" "$CASE_OUT" '
assert d["ok"] is False and d["count"] == 2
assert r[0]["target"] == "BV1TEST00001" and r[0]["ok"] is True and r[0]["page"] == 1
assert r[1]["target"] == "BV1BAD00002" and r[1]["ok"] is False and r[1]["exit"] == 2
assert r[1]["llm_path"] == ""
'
run_bili "$sb" BV1TEST00001 BV1BAD00002 --pages all --no-llm --json --jobs 2
expect_rc "展开失败（--jobs 2）退出码 1" 1 "$CASE_RC"
json_check "展开失败（--jobs 2）结果" "$CASE_OUT" '
assert d["ok"] is False and d["count"] == 2
assert r[0]["target"] == "BV1TEST00001" and r[0]["ok"] is True
assert r[1]["target"] == "BV1BAD00002" and r[1]["ok"] is False and r[1]["exit"] == 2
'

# ---------------------------------------------------------------- 5. 交互（PTY）

section "交互 ask 与 pref 传递（PTY）"
sb="$(new_sandbox pty_pref)"
marker="$sb/marker.jsonl"
export FAKE_LLM_MARKER="$marker"

run_pty "$sb" $'y\n' BV1TEST00001 BV1TEST00002 --json
expect_rc "批量答 y 退出码 0" 0 "$CASE_RC"
if [ -f "$marker" ] && [ "$(grep -c . "$marker")" -eq 2 ]; then
  pass "批量答 y 后每个目标都跑了 LLM（pref=always）"
else
  fail "批量答 y 后每个目标都跑了 LLM（pref=always）" "marker 行数=$(grep -c . "$marker" 2>/dev/null || echo 0)"
fi
json_check "批量答 y 的 JSON" "$CASE_OUT" '
assert d["ok"] is True and d["count"] == 2
assert all(x["ok"] and x["llm_path"].endswith("summary_llm_brief.md") for x in r)
'

: > "$marker"
run_pty "$sb" $'\n' BV1TEST00001 BV1TEST00002 --json
expect_rc "批量 [Y/n] 回车默认是" 0 "$CASE_RC"
if [ -f "$marker" ] && [ "$(grep -c . "$marker")" -eq 2 ]; then
  pass "[Y/n] 回车默认走 LLM"
else
  fail "[Y/n] 回车默认走 LLM" "marker 行数=$(grep -c . "$marker" 2>/dev/null || echo 0)"
fi

: > "$marker"
run_pty "$sb" $'n\n' BV1TEST00001 BV1TEST00002 --json
expect_rc "批量答 n 退出码 0" 0 "$CASE_RC"
if [ ! -f "$marker" ] || [ "$(grep -c . "$marker")" -eq 0 ]; then
  pass "批量答 n 不调用 LLM"
else
  fail "批量答 n 不调用 LLM" "marker 行数=$(grep -c . "$marker")"
fi
json_check "批量答 n 的 JSON" "$CASE_OUT" '
assert d["ok"] is True and all(x["llm_path"] == "" for x in r)
'
unset FAKE_LLM_MARKER

section "交互单条 [y/N] 默认否（PTY）"
sb="$(new_sandbox pty_single)"
marker="$sb/marker.jsonl"
export FAKE_LLM_MARKER="$marker"
run_pty "$sb" $'\n' BV1TEST00001 --json
expect_rc "单条 [y/N] 回车退出码 0" 0 "$CASE_RC"
if [ ! -f "$marker" ] || [ "$(grep -c . "$marker")" -eq 0 ]; then
  pass "单条 [y/N] 回车不调用 LLM"
else
  fail "单条 [y/N] 回车不调用 LLM" "marker 行数=$(grep -c . "$marker")"
fi
json_check "单条 [y/N] 回车的 JSON" "$CASE_OUT" '
assert d["ok"] is True and r[0]["llm_path"] == ""
'
run_pty "$sb" $'y\n' BV1TEST00001 --json
expect_rc "单条答 y 退出码 0" 0 "$CASE_RC"
if [ -f "$marker" ] && [ "$(grep -c . "$marker")" -eq 1 ]; then
  pass "单条答 y 调用一次 LLM"
else
  fail "单条答 y 调用一次 LLM" "marker 行数=$(grep -c . "$marker" 2>/dev/null || echo 0)"
fi
unset FAKE_LLM_MARKER

section "交互多 P 选择 + --json 去重（PTY）"
sb="$(new_sandbox pty_multi)"
run_pty "$sb" $'2\n' BV1MULTI0001 --no-llm --json
expect_rc "多 P 选 2 全部分P 退出码 0" 0 "$CASE_RC"
json_check "多 P 选 2 结果条数=3 且无重复记录" "$CASE_OUT" '
assert d["ok"] is True and d["count"] == 3
assert [x["page"] for x in r] == [1, 2, 3]
assert all(x["target"] == "BV1MULTI0001" and x["ok"] for x in r)
'
run_pty "$sb" $'3\n1,3\n' BV1MULTI0001 --no-llm --json
expect_rc "多 P 选 3 指定页码 退出码 0" 0 "$CASE_RC"
json_check "多 P 选 3 结果页=[1,3] 且无重复记录" "$CASE_OUT" '
assert d["ok"] is True and d["count"] == 2
assert [x["page"] for x in r] == [1, 3]
assert [x["part"] for x in r] == ["P1 标题", "P3 标题"]
'

section "菜单 3 修改配置后 load_config 重载（PTY）"
sb="$(new_sandbox pty_menu)"
run_pty "$sb" $'3\n13\nreload-test-model\n0\n5\n0\n'
expect_rc "菜单流程退出码 0" 0 "$CASE_RC"
if grep -qF 'LLM：reload-test-model @' "$CASE_OUT"; then
  pass "菜单 3 返回后 load_config 生效（doctor 显示新模型）"
else
  fail "菜单 3 返回后 load_config 生效" "doctor 输出未出现新模型"
fi
if [ "$("$PY" "$sb/bin/cfg.py" get LLM_MODEL)" = "reload-test-model" ]; then
  pass "配置已写入 config.sh"
else
  fail "配置已写入 config.sh"
fi

# ---------------------------------------------------------------- 汇总

printf '\n====================\n通过 %d，失败 %d\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  printf '失败用例：\n'
  for name in "${FAILED[@]}"; do
    printf '  - %s\n' "$name"
  done
  exit 1
fi
exit 0
