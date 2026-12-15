#!/usr/bin/env bash
# =============================================================================
#  bili.sh —— B站视频总结工具（交互式入口）
#
#  用法：
#    ./bili.sh                    交互菜单
#    ./bili.sh BV1xxxxxxxxx       直接总结一条视频（也接受链接/短链）
#    ./bili.sh config             修改配置（交互）
#    ./bili.sh config list        列出配置（私密项脱敏）
#    ./bili.sh config set K V     直接改一项
#    ./bili.sh doctor             环境自检
#
#  说明：
#    - 真实凭据只存在于 config.sh（.gitignore 里），模板是 config.example.sh
#    - 首次运行会自动从模板生成 config.sh
# =============================================================================
set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PROJECT_DIR
CONFIG="$PROJECT_DIR/config.sh"
EXAMPLE="$PROJECT_DIR/config.example.sh"
PY="${PYTHON:-python3}"

if [ -t 1 ]; then
  C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'
  C_DIM=$'\033[2m'; C_B=$'\033[1m'; C_OFF=$'\033[0m'
else
  C_OK=; C_WARN=; C_ERR=; C_DIM=; C_B=; C_OFF=
fi

JSON_MODE=0
IN_BATCH=0
JOBS=1
ASK_MODE=""
LAST_PAGES=0
for _arg in "$@"; do
  [ "$_arg" = "--json" ] && JSON_MODE=1
done
if [ "$JSON_MODE" = "1" ]; then
  exec 3>&1
  exec 1>&2
  JSON_TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/bili-json.XXXXXX")" || exit 1
  JSON_SEQ=0
  trap 'rm -rf "$JSON_TMP_DIR"' EXIT
fi

ok()   { printf '%s✅%s %s\n' "$C_OK" "$C_OFF" "$*"; }
warn() { printf '%s⚠️ %s%s\n' "$C_WARN" "$*" "$C_OFF"; }
err()  { printf '%s❌ %s%s\n' "$C_ERR" "$*" "$C_OFF" >&2; }
dim()  { printf '%s%s%s\n' "$C_DIM" "$*" "$C_OFF"; }

ask() {          # ask "提示" [默认值 y|n] → 返回 0=是 / 1=否
  local prompt="$1" def="${2:-y}" answer
  read -r -p "$prompt" answer || return 1
  case "${answer:-$def}" in
    y|Y|yes|YES) return 0 ;;
    *) return 1 ;;
  esac
}

ensure_config() {
  if [ ! -f "$CONFIG" ]; then
    cp "$EXAMPLE" "$CONFIG" || { err "无法生成 config.sh"; exit 1; }
    chmod 600 "$CONFIG" 2>/dev/null || true
    printf '\n%s首次运行：已从模板生成 config.sh%s\n' "$C_B" "$C_OFF"
    dim "  下一步：填 B站 cookie（菜单 2），否则接口会返回 -101"
    dim "  文件：$CONFIG"
  fi
}

load_config() {
  # shellcheck disable=SC1090
  . "$CONFIG"
  export OUTPUT_DIR CACHE_DIR
  export BILI_COOKIE BILI_SESSDATA BILI_BILI_JCT BILI_DEDEUSERID BILI_BUVID3 BILI_BUVID4
  export BILI_RETRIES
  export LLM_ENABLE LLM_BASE_URL LLM_API_KEY LLM_MODEL LLM_TEMPERATURE \
         LLM_MAX_TOKENS LLM_TIMEOUT LLM_RETRIES LLM_ON_OFFICIAL LLM_MODE LLM_STYLE LLM_THINKING \
         LLM_REASONING_EFFORT LLM_EXTRA_BODY \
         LLM_DIRECT_MAX_CHARS LLM_CHUNK_CHARS LLM_CHUNK_SUMMARY_CHARS
  export ASR_ENABLE ASR_ENGINE ASR_LANG ASR_BIN ASR_MODEL_PATH ASR_CMD \
         ASR_BASE_URL ASR_API_KEY ASR_MODEL ASR_TIMEOUT
  export AUTO_ASR KEEP_AUDIO VERBOSE
  # 相对路径按项目目录解析（config.sh 里默认写的是 videos / cache）
  case "$OUTPUT_DIR" in
    /*) ;;
    "") OUTPUT_DIR="$PROJECT_DIR/videos" ;;
    *) OUTPUT_DIR="$PROJECT_DIR/${OUTPUT_DIR#./}" ;;
  esac
  case "$CACHE_DIR" in
    /*) ;;
    "") CACHE_DIR="$PROJECT_DIR/cache" ;;
    *) CACHE_DIR="$PROJECT_DIR/${CACHE_DIR#./}" ;;
  esac
  mkdir -p "$OUTPUT_DIR" "$CACHE_DIR" 2>/dev/null || true
}

usage() {
  cat <<EOF
${C_B}B站视频总结${C_OFF}

  bili                          交互菜单（未设别名时用 bash bili.sh）
  bili <BV号|链接> [--llm|--no-llm] [--mode M] [--json] [--retries N]
  bili <BV号|链接> --all-p | --page N | --pages 1,3-5
                                分P处理，产物在 <视频目录>/P<N>/
                                直接总结；--llm 强制再跑自己的 LLM；
                                --mode 指定 brief/notes/comment/narrative/qa
  bili <BV1> <BV2> ... [选项]   批量总结（自动去重，失败的继续跑后面的）
                                --jobs N 并发处理（1-4，默认 1）
                                加 --json 时 stdout 只输出机器可读结果
                                --retries N 覆盖 LLM 与 B站接口的重试次数（0 关闭）
  bili config [list|set]        改配置 / 看配置
  bili doctor                   环境自检

产物：${OUTPUT_DIR:-$PROJECT_DIR/videos}/<标题>_<BV号>_<时间>/
  summary.md        官方 AI 总结（摘要 + 时间戳提纲）
  transcript.txt    逐句字幕（给 LLM 用）
  summary_llm_<模式>.md  自己的 LLM 总结（可选）
  meta.json         原始接口数据
EOF
}

# ---------------------------------------------------------------- 总结一条视频

llm_choice() {      # $1=命令行偏好 always|never|""  $2=配置值  $3=交互提示  $4=默认 y|n
  case "${1:-}" in
    always) return 0 ;;
    never)  return 1 ;;
  esac
  case "${2:-ask}" in
    always) return 0 ;;
    never)  return 1 ;;
  esac
  [ -t 0 ] && ask "${3:-要用 LLM 再总结一版吗？[y/N] }" "${4:-y}"
}

llm_summarize() {   # $1=outdir $2=title $3=源文件 $4=模式（可空，回落到 LLM_MODE）
  local outdir="$1" title="$2" src="$3" mode="${4:-${LLM_MODE:-brief}}"
  local out="$outdir/summary_llm_${mode}.md"
  local -a chap_args=()
  [ -f "$outdir/chapters.json" ] && chap_args=(--chapters "$outdir/chapters.json")
  if [ "${LLM_ENABLE:-0}" != "1" ]; then
    warn "config.sh 里 LLM_ENABLE=0，跳过 LLM 总结"
    return 0
  fi
  if [ -z "${LLM_MODEL:-}" ] || [ -z "${LLM_BASE_URL:-}" ]; then
    warn "LLM 未配置（LLM_BASE_URL / LLM_MODEL 为空）"
    dim "  去菜单 2 填，或用 ./bili.sh config set LLM_MODEL <模型名>"
    return 0
  fi
  echo
  echo "▶ 调用 LLM 生成自己的总结…"
  echo "   模型：$LLM_MODEL · 模式：$mode"
  if "$PY" "$PROJECT_DIR/bin/summarize.py" \
        --in "$src" --out "$out" --title "$title" \
        --duration "${DURATION:-0}" --mode "$mode" "${chap_args[@]}"; then
    ok "已生成 $out"
    LAST_LLM_PATH="$out"
  else
    err "LLM 总结失败（上面的报错为准）"
    return 1
  fi
  return 0
}

asr_flow() {        # $1=outdir $2=bvid $3=title
  local outdir="$1" bvid="$2" title="$3" audio
  echo
  echo "▶ 下载音频并转写…"
  if ! audio="$("$PY" "$PROJECT_DIR/bin/bili_audio.py" "$bvid" --cache "$CACHE_DIR")"; then
    err "取音频失败"
    return 1
  fi
  if ! "$PY" "$PROJECT_DIR/bin/asr.py" --audio "$audio" --out "$outdir/transcript.txt"; then
    err "转写失败"
    return 1
  fi
  ok "转写完成：$outdir/transcript.txt"
  [ "${KEEP_AUDIO:-0}" = "1" ] || rm -f "$audio"

  if [ -n "$title" ] && ask "用 LLM 把转写整理成总结？[Y/n] "; then
    llm_summarize "$outdir" "$title" "$outdir/transcript.txt" || return 1
  fi
}

summarize_target() {  # $1=目标 $2=always/never $3=模式（均可空）
  local target="${1:-}" llm_pref="${2:-}" mode_pref="${3:-}" page_pref="${4:-}" outdir rc
  LAST_OUTDIR=""; LAST_LLM_PATH=""; LAST_PAGE="$page_pref"; LAST_PAGES=0
  if [ -z "$target" ]; then
    read -r -p "BV号 / 链接 / b23.tv 短链：" target
  fi
  [ -z "$target" ] && { warn "没有输入，已取消"; return 1; }

  # 交互式：多 P 视频先问处理哪些分P；命令行已指定页码时跳过
  if [ -z "$page_pref" ] && [ -z "${_pages:-}" ] && [ "${IN_BATCH:-0}" = "0" ] && [ -t 0 ]; then
    local plist cnt choice spec
    plist="$("$PY" "$PROJECT_DIR/bin/bili_api.py" --list-pages "$target" --pages all 2>/dev/null)" || plist=""
    cnt=$(printf '%s\n' "$plist" | grep -c . || true)
    if [ "${cnt:-0}" -gt 1 ]; then
      echo
      dim "   检测到 $cnt 个分P"
      echo "   1) 只处理 P1"
      echo "   2) 全部分P"
      echo "   3) 指定页码（如 1,3-5）"
      read -r -p "   选择 [1]：" choice
      case "${choice:-1}" in
        2) summarize_pages "$target" "$llm_pref" "$mode_pref" all; rc=$?
           LAST_PAGES=1; return $rc ;;
        3) read -r -p "   页码：" spec
           if [ -z "$spec" ]; then warn "没有输入页码，已取消"; return 1; fi
           summarize_pages "$target" "$llm_pref" "$mode_pref" "$spec"; rc=$?
           LAST_PAGES=1; return $rc ;;
        *) : ;;
      esac
    fi
  fi

  echo
  echo "▶ 取 B站官方数据（总结 / 提纲 / 字幕）…"
  local -a api_args=("$target" --out "$OUTPUT_DIR")
  [ -n "$page_pref" ] && api_args+=(--page "$page_pref")
  outdir="$("$PY" "$PROJECT_DIR/bin/bili_api.py" "${api_args[@]}")"
  rc=$?
  case $rc in
    0) : ;;
    2) err "视频不存在或链接认不出来"; return 2 ;;
    3) err "登录态失效：去菜单 2 更新 BILI_SESSDATA"; return 3 ;;
    4) : ;;                       # 没有官方总结，但可能拿到字幕
    *) err "接口异常（退出码 $rc）"; return "$rc" ;;
  esac
  [ -z "$outdir" ] && { err "没有拿到产物目录"; return 1; }
  LAST_OUTDIR="$outdir"

  local OK=0 HAS_SUMMARY=0 HAS_TRANSCRIPT=0 TITLE="" REASON="" \
        TRANSCRIPT_PATH="" TRANSCRIPT_TS_PATH="" SUMMARY_PATH="" BVID="" DURATION=0
  eval "$("$PY" "$PROJECT_DIR/bin/cfg.py" status "$outdir")"

  echo
  echo "${C_B}预检${C_OFF}"
  dim "  标题：${TITLE:-（未知）}"
  dim "  官方总结：$([ "${HAS_SUMMARY:-0}" = "1" ] && echo "有" || echo "无")"
  dim "  字幕：$([ "${HAS_TRANSCRIPT:-0}" = "1" ] && echo "有" || echo "无")"
  case "${PAGES:-1}" in
    ""|*[!0-9]*) : ;;
    *)
      if [ "${PAGES:-1}" -gt 1 ]; then
        dim "  分P：P${PAGE:-1} / 共 ${PAGES} P${PART:+ · ${PART}}"
      fi ;;
  esac
  case "${CHAPTERS:-0}" in
    ""|*[!0-9]*) : ;;
    *) [ "${CHAPTERS:-0}" -gt 0 ] && dim "  章节：${CHAPTERS} 段" ;;
  esac
  dim "  目录：$outdir"

  if [ "${HAS_SUMMARY:-0}" = "1" ]; then
    ok "官方 AI 总结已保存：${SUMMARY_PATH##*/}"
    if llm_choice "$llm_pref" "${LLM_ON_OFFICIAL:-ask}" \
                   "官方已有 AI 总结，要再用你自己的 LLM 总结一版吗？[y/N] " n; then
      local src="${TRANSCRIPT_TS_PATH:-$TRANSCRIPT_PATH}"
      # 没有字幕时，用自己的话重写官方摘要本身
      [ -n "$src" ] || src="$SUMMARY_PATH"
      llm_summarize "$outdir" "$TITLE" "$src" "$mode_pref" || return 1
    fi
    return 0
  fi

  if [ "${HAS_TRANSCRIPT:-0}" = "1" ]; then
    warn "官方没有 AI 总结，但拿到了逐句字幕"
    if llm_choice "$llm_pref" ask "用 LLM 把字幕整理成总结？[Y/n] "; then
      llm_summarize "$outdir" "$TITLE" "${TRANSCRIPT_TS_PATH:-$TRANSCRIPT_PATH}" "$mode_pref" || return 1
    fi
    return 0
  fi

  warn "这条视频没有可用的总结或字幕"
  [ -n "${REASON:-}" ] && dim "   原因：$REASON"
  if [ "${ASR_ENABLE:-0}" = "1" ]; then
    if [ "${AUTO_ASR:-0}" = "1" ] || ask "启用 ASR 转写（可能很慢）？[y/N] " n; then
      asr_flow "$outdir" "$BVID" "$TITLE"
      return $?
    fi
  else
    dim "   想转写：菜单 2 → 启用 ASR（ASR_ENABLE=1），或改用一个有字幕的视频"
  fi
  return 4
}

# ---------------------------------------------------------------- 分 P

summarize_pages() {  # $1=目标 $2=LLM 偏好 $3=模式 $4=页码 spec（all / 1,3-5）
  local target="$1" pref="${2:-}" mode="${3:-}" spec="${4:-all}"
  local list
  list="$("$PY" "$PROJECT_DIR/bin/bili_api.py" --list-pages "$target" --pages "$spec")" || {
    err "取分P列表失败：$target"; return 2; }
  if [ -z "$list" ]; then
    err "没有匹配的分P：$spec"
    return 2
  fi

  local -a nums=()
  local p part
  while IFS=$'\t' read -r p part; do
    [ -n "$p" ] && nums+=("$p")
  done <<< "$list"

  if [ -z "$pref" ]; then
    if [ "${LLM_ENABLE:-0}" != "1" ]; then
      pref=never
    elif [ -t 0 ]; then
      if ask "对每个分P都用 LLM 总结？[Y/n] "; then
        pref=always
      else
        pref=never
      fi
    fi
  fi

  local total=${#nums[@]} i=0 good=0 bad=0 t0 rc
  echo
  echo "${C_B}共 ${total} 个分P${C_OFF}"
  for p in "${nums[@]}"; do
    i=$((i + 1))
    echo
    printf '%s──── [%d/%d] P%s ────%s\n' "$C_DIM" "$i" "$total" "$p" "$C_OFF"
    t0=$(date +%s)
    summarize_target "$target" "$pref" "$mode" "$p"; rc=$?
    json_record "$target" "$rc" "$(( $(date +%s) - t0 ))"
    if [ "$rc" -eq 0 ]; then
      good=$((good + 1))
    else
      bad=$((bad + 1))
    fi
  done

  echo
  if [ "$bad" -eq 0 ]; then
    ok "全部分P完成：$good 个"
    return 0
  fi
  warn "分P完成：成功 $good 个 · 失败 $bad 个"
  return 1
}

# ---------------------------------------------------------------- JSON 汇总

json_record() {   # $1=target $2=exit $3=秒数 [$4=序号]
  [ "${JSON_MODE:-0}" = "1" ] || return 0
  local seq outdir="${LAST_OUTDIR:-}" llm="${LAST_LLM_PATH:-}" page="${LAST_PAGE:-}"
  seq="${4:-}"
  if [ -z "$seq" ]; then
    JSON_SEQ=$((JSON_SEQ + 1))
    seq=$(printf '%04d' "$JSON_SEQ")
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$outdir" "$llm" "$page" > "$JSON_TMP_DIR/$seq.meta"
  if [ -n "$outdir" ] && [ -f "$outdir/result.json" ]; then
    cp "$outdir/result.json" "$JSON_TMP_DIR/$seq.result.json"
  fi
}

emit_json() {
  [ "${JSON_MODE:-0}" = "1" ] || return 0
  "$PY" "$PROJECT_DIR/bin/report.py" --dir "$JSON_TMP_DIR" \
        --mode "${_mode:-${LLM_MODE:-}}" >&3
  rm -rf "$JSON_TMP_DIR"
}

# ---------------------------------------------------------------- 批量

batch_collect() {   # 交互：逐行读入，空行开始
  echo "${C_B}批量总结${C_OFF}"
  dim "  粘贴 BV 号 / 链接，空格、逗号或换行分隔；空行开始"
  local line tok page_choice
  local -a all=()
  while IFS= read -r line; do
    [ -z "${line//[[:space:]]/}" ] && break
    for tok in ${line//,/ }; do
      [ -n "$tok" ] && all+=("$tok")
    done
  done
  if [ ${#all[@]} -eq 0 ]; then
    warn "没有输入"
    return 1
  fi

  echo
  echo "分P 处理方式："
  echo "  1) 不展开，每个视频只处理默认页"
  echo "  2) 全部分P"
  echo "  3) 指定页码（如 1,3-5）"
  read -r -p "  选择 [1]：" page_choice
  _pages=""
  case "${page_choice:-1}" in
    2) _pages="all" ;;
    3) read -r -p "  页码：" _pages
       if [ -z "$_pages" ]; then
         warn "没有输入页码，按默认页处理"
         _pages=""
       fi ;;
    *) : ;;
  esac

  ask_mode
  ask_retries
  ask_jobs
  batch_summarize "" "$ASK_MODE" "${all[@]}"
}

batch_wait_one() {  # 等待一个后台任务并结算
  local pid rc k nt
  wait -n -p pid
  rc=$?
  for k in "${!BATCH_PIDS[@]}"; do
    if [ "${BATCH_PIDS[$k]}" = "$pid" ]; then
      nt="${BATCH_NAMES[$k]}"
      unset 'BATCH_PIDS[k]' 'BATCH_NAMES[k]'
      if [ "$rc" -eq 0 ]; then
        BATCH_GOOD=$((BATCH_GOOD + 1))
        printf '  %s %s\n' "$C_OK✅$C_OFF" "$nt"
      else
        BATCH_BAD=$((BATCH_BAD + 1))
        BATCH_FAILED+=("$nt")
        printf '  %s %s（退出码 %s）\n' "$C_ERR❌$C_OFF" "$nt" "$rc"
      fi
      return 0
    fi
  done
  return 1
}

batch_summarize() { # $1=LLM 偏好 always|never|""  $2=模式；其余为目标
  local pref="${1:-}" mode="${2:-}"; shift 2
  if [ $# -eq 0 ]; then
    warn "没有可总结的目标"
    return 2
  fi

  # 去重（保持顺序），顺带拆开逗号
  local -a list=() failed=()
  local -A seen=()
  local raw part
  for raw in "$@"; do
    for part in ${raw//,/ }; do
      [ -z "$part" ] && continue
      [ -n "${seen[$part]:-}" ] && continue
      seen[$part]=1
      list+=("$part")
    done
  done

  # 批量只问一次；LLM 关闭时直接不跑
  if [ -z "$pref" ]; then
    if [ "${LLM_ENABLE:-0}" != "1" ]; then
      pref=never
    elif [ -t 0 ]; then
      if ask "对每个视频都用 LLM 再总结一版？[Y/n] "; then
        pref=always
      else
        pref=never
      fi
    fi
  fi

  # 展开成任务：target|page，page 为空表示按默认页
  local -a tasks=()
  local spec="${_pages:-${_page:-}}" t p plist rc_expand
  if [ -n "$spec" ]; then
    dim "   展开分P：$spec"
    for t in "${list[@]}"; do
      plist="$("$PY" "$PROJECT_DIR/bin/bili_api.py" --list-pages "$t" --pages "$spec" 2>/dev/null)"
      rc_expand=$?
      if [ "$rc_expand" -ne 0 ] || [ -z "$plist" ]; then
        warn "分P 展开失败，已跳过：$t"
        tasks+=("$t|!")
        continue
      fi
      while IFS=$'\t' read -r p part; do
        [ -n "$p" ] && tasks+=("$t|$p")
      done <<< "$plist"
    done
  else
    for t in "${list[@]}"; do
      tasks+=("$t|")
    done
  fi

  local total=${#tasks[@]} i=0 good=0 bad=0 t0 rc idx log entry pg label
  if [ "$total" -eq 0 ]; then
    warn "没有可执行的任务"
    for t in "${failed[@]}"; do dim "   跳过：$t"; done
    return 1
  fi

  IN_BATCH=1
  echo
  echo "${C_B}共 ${total} 个任务${C_OFF}  ${C_DIM}模式 ${mode:-${LLM_MODE:-brief}}${C_OFF}"
  if [ "${JOBS:-1}" -gt 1 ]; then
    dim "   并发 $JOBS（日志：$CACHE_DIR/logs）"
    mkdir -p "$CACHE_DIR/logs"
    BATCH_PIDS=(); BATCH_NAMES=(); BATCH_FAILED=()
    BATCH_GOOD=0; BATCH_BAD=0
    for entry in "${tasks[@]}"; do
      i=$((i + 1))
      t="${entry%%|*}"; pg="${entry#*|}"
      if [ "$pg" = "!" ]; then
        label="$t（分P展开失败）"
      else
        label="$t"; [ -n "$pg" ] && label="$t P$pg"
      fi
      idx=$(printf '%04d' "$i")
      printf '%s──── [%d/%d] %s ────%s\n' "$C_DIM" "$i" "$total" "$label" "$C_OFF"
      if [ "$pg" = "!" ]; then
        LAST_OUTDIR=""; LAST_LLM_PATH=""; LAST_PAGE=""
        json_record "$t" 2 0 "$idx"
        BATCH_BAD=$((BATCH_BAD + 1)); BATCH_FAILED+=("$t")
        continue
      fi
      while [ "${#BATCH_PIDS[@]}" -ge "$JOBS" ]; do
        batch_wait_one || break
      done
      log="$CACHE_DIR/logs/$(date +%Y%m%d-%H%M%S)-$idx.log"
      (
        t0=$(date +%s)
        summarize_target "$t" "$pref" "$mode" "$pg" >"$log" 2>&1; rc=$?
        json_record "$t" "$rc" "$(( $(date +%s) - t0 ))" "$idx"
        exit "$rc"
      ) &
      BATCH_PIDS+=("$!"); BATCH_NAMES+=("$label")
    done
    while [ "${#BATCH_PIDS[@]}" -gt 0 ]; do
      batch_wait_one || break
    done
    good=$BATCH_GOOD; bad=$BATCH_BAD
    for t in "${BATCH_FAILED[@]}"; do failed+=("$t"); done
    dim "   任务日志：$CACHE_DIR/logs"
  else
    for entry in "${tasks[@]}"; do
      i=$((i + 1))
      t="${entry%%|*}"; pg="${entry#*|}"
      if [ "$pg" = "!" ]; then
        label="$t（分P展开失败）"
      else
        label="$t"; [ -n "$pg" ] && label="$t P$pg"
      fi
      echo
      printf '%s──── [%d/%d] %s ────%s\n' "$C_DIM" "$i" "$total" "$label" "$C_OFF"
      if [ "$pg" = "!" ]; then
        LAST_OUTDIR=""; LAST_LLM_PATH=""; LAST_PAGE=""
        json_record "$t" 2 0
        bad=$((bad + 1)); failed+=("$t")
        continue
      fi
      t0=$(date +%s)
      summarize_target "$t" "$pref" "$mode" "$pg"; rc=$?
      json_record "$t" "$rc" "$(( $(date +%s) - t0 ))"
      if [ "$rc" -eq 0 ]; then
        good=$((good + 1))
      else
        bad=$((bad + 1)); failed+=("$label")
      fi
    done
  fi

  IN_BATCH=0
  echo
  if [ "$bad" -eq 0 ]; then
    ok "全部完成：$good 个"
    return 0
  fi
  warn "完成：成功 $good 个 · 失败 $bad 个"
  for t in "${failed[@]}"; do dim "   失败：$t"; done
  return 1
}

# ---------------------------------------------------------------- 自检

doctor() {
  local bad=0
  echo "${C_B}环境自检${C_OFF}"
  echo

  for cmd in python3 ffmpeg git; do
    if command -v "$cmd" >/dev/null 2>&1; then
      ok "$cmd：$(command -v "$cmd")"
    else
      err "$cmd：未安装"; bad=1
    fi
  done

  if [ -f "$CONFIG" ]; then
    ok "config.sh 存在"
  else
    err "config.sh 不存在（运行 ./bili.sh 生成）"; bad=1
  fi

  if [ -n "${BILI_COOKIE:-}" ]; then
    ok "B站 cookie 已填（整段粘贴，${#BILI_COOKIE} 字符，运行时自动截取）"
  elif [ -n "${BILI_SESSDATA:-}" ]; then
    ok "B站 cookie 已填（分字段，SESSDATA ${#BILI_SESSDATA} 字符）"
  else
    err "B站 cookie 未填：conclusion 接口会返回 -101"; bad=1
  fi

  if [ "${LLM_ENABLE:-0}" = "1" ]; then
    if [ -n "${LLM_BASE_URL:-}" ] && [ -n "${LLM_MODEL:-}" ] && [ -n "${LLM_API_KEY:-}" ]; then
      ok "LLM：$LLM_MODEL @ $LLM_BASE_URL"
    else
      warn "LLM_ENABLE=1 但配置不全（BASE_URL / MODEL / API_KEY）"
    fi
  else
    dim "LLM 已关闭"
  fi

  if [ "${ASR_ENABLE:-0}" = "1" ]; then
    if [ "${ASR_ENGINE:-local}" = "cloud" ]; then
      [ -n "${ASR_BASE_URL:-}" ] && [ -n "${ASR_API_KEY:-}" ] \
        && ok "ASR：cloud $ASR_MODEL" || warn "云端 ASR 配置不全"
    else
      local bin="${ASR_BIN:-$(command -v whisper-cli || true)}"
      if [ -n "$bin" ] && [ -x "$bin" ]; then ok "ASR：$bin"; else warn "ASR 已开启但找不到 whisper-cli"; fi
      [ -f "${ASR_MODEL_PATH:-/nonexistent}" ] && ok "模型：$ASR_MODEL_PATH" \
        || warn "模型文件不存在：${ASR_MODEL_PATH:-未设置}"
    fi
  else
    dim "ASR 已关闭"
  fi

  if [ -w "$OUTPUT_DIR" ]; then ok "产物目录可写：$OUTPUT_DIR"; else err "产物目录不可写：$OUTPUT_DIR"; bad=1; fi

  if [ -d "$PROJECT_DIR/.git" ]; then
    local n; n=$(git -C "$PROJECT_DIR" status --porcelain 2>/dev/null | wc -l)
    ok "git 仓库已初始化（$n 个未提交改动）"
  else
    dim "未初始化 git"
  fi

  echo
  [ "$bad" = "0" ] && ok "自检通过" || warn "自检发现问题，见上"
  return 0
}

# ---------------------------------------------------------------- 交互选项

ask_mode() {   # 设置 ASK_MODE；空串表示用配置默认
  echo "总结模式："
  echo "  1) brief    速读卡"
  echo "  2) notes    完整笔记"
  echo "  3) comment  评论区版"
  echo "  4) narrative 短文"
  echo "  5) qa       问答卡"
  echo "  0) 用配置默认（${LLM_MODE:-brief}）"
  local ch
  read -r -p "  选择 [0]：" ch
  case "${ch:-0}" in
    1) ASK_MODE=brief ;;
    2) ASK_MODE=notes ;;
    3) ASK_MODE=comment ;;
    4) ASK_MODE=narrative ;;
    5) ASK_MODE=qa ;;
    *) ASK_MODE="" ;;
  esac
}

ask_retries() {   # 直接回车沿用配置；每次运行前先恢复配置值
  local v base
  base="$("$PY" "$PROJECT_DIR/bin/cfg.py" get LLM_RETRIES 2>/dev/null)"
  case "$base" in
    ""|*[!0-9]*) base=2 ;;
  esac
  export LLM_RETRIES="$base" BILI_RETRIES="$base"
  read -r -p "重试次数 [$base]（0 关闭）：" v
  if [ -n "$v" ]; then
    case "$v" in
      *[!0-9]*) warn "不是数字，沿用配置" ;;
      *) export LLM_RETRIES="$v" BILI_RETRIES="$v" ;;
    esac
  fi
}

ask_jobs() {
  local v
  read -r -p "并发数 [1-4，默认 1]：" v
  case "${v:-1}" in
    1|2|3|4) JOBS="$v" ;;
    *) warn "无效，按 1 处理"; JOBS=1 ;;
  esac
}

# ---------------------------------------------------------------- 菜单

menu_single() {
  local target
  read -r -p "BV号 / 链接 / b23.tv 短链：" target || return 1
  [ -z "$target" ] && { warn "没有输入，已取消"; return 1; }
  echo
  _pages=""
  _page=""
  ask_mode
  ask_retries
  summarize_target "$target" "" "$ASK_MODE"
}

menu() {
  if [ ! -t 0 ]; then
    usage; return 1
  fi
  while true; do
    echo
    echo "${C_B}B站视频总结${C_OFF}  ${C_DIM}$PROJECT_DIR${C_OFF}"
    echo "  1) 总结一条视频"
    echo "  2) 批量总结（多个 BV）"
    echo "  3) 修改配置"
    echo "  4) 查看当前配置"
    echo "  5) 环境自检"
    echo "  0) 退出"
    local ch
    read -r -p "选择：" ch || return 0
    case "$ch" in
      1) menu_single ;;
      2) batch_collect ;;
      3) "$PY" "$PROJECT_DIR/bin/cfg.py" menu; load_config ;;
      4) "$PY" "$PROJECT_DIR/bin/cfg.py" list ;;
      5) doctor ;;
      0|q|"") return 0 ;;
      *) warn "无效选择" ;;
    esac
  done
}

# ---------------------------------------------------------------- 入口

ensure_config
load_config

cmd="${1:-}"
case "$cmd" in
  ""|menu)          menu ;;
  -h|--help|help)   usage ;;
  config)
    shift
    case "${1:-menu}" in
      ""|menu) "$PY" "$PROJECT_DIR/bin/cfg.py" menu ;;
      list)    "$PY" "$PROJECT_DIR/bin/cfg.py" list ;;
      check)   "$PY" "$PROJECT_DIR/bin/cfg.py" check ;;
      set)
        shift
        if [ $# -lt 2 ]; then
          err "用法：./bili.sh config set KEY VALUE"
          exit 2
        fi
        "$PY" "$PROJECT_DIR/bin/cfg.py" set "$1" "$2" ;;
      *) err "未知 config 子命令：$1"; exit 2 ;;
    esac
    ;;
  doctor) doctor ;;
  *)
    _targets=()
    _pref=""
    _mode=""
    _retries=""
    _page=""
    _pages=""
    _jobs=""
    _need_mode=0
    _need_retries=0
    _need_page=0
    _need_pages=0
    _need_jobs=0
    _all_p=0
    _pages_opt=0
    for _a in "$@"; do
      case "$_a" in
        --llm)    _pref=always ;;
        --no-llm) _pref=never ;;
        --json)   : ;;
        --mode)   _need_mode=1 ;;
        --retries) _need_retries=1 ;;
        --all-p)   _pages="all"; _all_p=1 ;;
        --page)    _need_page=1 ;;
        --pages)   _need_pages=1; _pages_opt=1 ;;
        --jobs)    _need_jobs=1 ;;
        -h|--help) usage; exit 0 ;;
        -*) err "未知选项：$_a"; exit 2 ;;
        *)
          if [ "$_need_retries" = "1" ]; then
            _retries="$_a"; _need_retries=0
          elif [ "$_need_page" = "1" ]; then
            _page="$_a"; _need_page=0
          elif [ "$_need_pages" = "1" ]; then
            _pages="$_a"; _need_pages=0
          elif [ "$_need_jobs" = "1" ]; then
            _jobs="$_a"; _need_jobs=0
          elif [ "$_need_mode" = "1" ]; then
            _mode="$_a"; _need_mode=0
          else
            _targets+=("$_a")
          fi ;;
      esac
    done
    if [ "${_need_mode:-0}" = "1" ]; then
      err "--mode 缺少取值（brief/notes/comment/narrative/qa）"; exit 2
    fi
    if [ "${_need_retries:-0}" = "1" ]; then
      err "--retries 缺少取值（0 表示不重试）"; exit 2
    fi
    if [ "${_need_page:-0}" = "1" ]; then
      err "--page 缺少取值（如 --page 2）"; exit 2
    fi
    if [ "${_need_pages:-0}" = "1" ]; then
      err "--pages 缺少取值（如 --pages 1,3-5 或 all）"; exit 2
    fi
    if [ "${_need_jobs:-0}" = "1" ]; then
      err "--jobs 缺少取值（1-4）"; exit 2
    fi
    if [ -n "${_jobs:-}" ]; then
      case "$_jobs" in
        *[!0-9]*) err "--jobs 只能是 1-4：$_jobs"; exit 2 ;;
      esac
      if [ "$_jobs" -lt 1 ] || [ "$_jobs" -gt 4 ]; then
        err "--jobs 只能是 1-4：$_jobs"; exit 2
      fi
      JOBS="$_jobs"
    fi
    if [ -n "${_page:-}" ] && [ -n "${_pages:-}" ]; then
      err "--page 与 --pages/--all-p 不能同时使用"; exit 2
    fi
    if [ "${_all_p:-0}" = "1" ] && [ "${_pages_opt:-0}" = "1" ]; then
      err "--all-p 与 --pages 不能同时使用"; exit 2
    fi
    if [ -n "${_page:-}" ] && [ "${#_targets[@]}" -gt 1 ]; then
      err "--page 只能用于单个视频；批量请用 --pages 1,2 或 --all-p"; exit 2
    fi
    if [ -n "${_page:-}" ]; then
      case "$_page" in
        *[!0-9]*) err "--page 只能是正整数：$_page"; exit 2 ;;
      esac
      if [ "$_page" -eq 0 ] 2>/dev/null; then
        err "--page 只能是正整数：$_page"; exit 2
      fi
    fi
    if [ -n "${_retries:-}" ]; then
      case "$_retries" in
        *[!0-9]*) err "--retries 只能是 0 或正整数：$_retries"; exit 2 ;;
      esac
      export LLM_RETRIES="$_retries"
      export BILI_RETRIES="$_retries"
    fi
    case "${_mode:-}" in
      ""|brief|notes|comment|narrative|qa) ;;
      *) err "未知模式：$_mode（可选 brief/notes/comment/narrative/qa）"; exit 2 ;;
    esac
    if [ ${#_targets[@]} -eq 0 ]; then
      err "没有输入 BV 号或链接"; exit 2
    elif [ ${#_targets[@]} -eq 1 ] && { [ -n "${_page:-}" ] || [ -n "${_pages:-}" ]; }; then
      summarize_pages "${_targets[0]}" "$_pref" "${_mode:-}" "${_pages:-$_page}"; _rc=$?
    elif [ ${#_targets[@]} -eq 1 ]; then
      _t0=$(date +%s)
      summarize_target "${_targets[0]}" "$_pref" "${_mode:-}"; _rc=$?
      if [ "${LAST_PAGES:-0}" != "1" ]; then
        json_record "${_targets[0]}" "$_rc" "$(( $(date +%s) - _t0 ))"
      fi
    else
      batch_summarize "$_pref" "${_mode:-}" "${_targets[@]}"; _rc=$?
    fi
    emit_json
    exit "${_rc:-0}"
    ;;
esac
