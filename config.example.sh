#!/usr/bin/env bash
# =============================================================================
#  config.example.sh —— 配置模板（进 git，值全部为空）
#
#  用法：
#    1. 首次运行 `bash bili.sh` 会自动把它复制成 config.sh
#    2. 只改 config.sh，不要改 config.example.sh（本文件是模板，会被覆盖）
#    3. config.sh 已在 .gitignore 里，凭据不会进版本库
#
#  约定：
#    - 本文件会被 bash `source`，只写 KEY="value"，不要写命令
#    - 金额/路径等值请用双引号包住
#    - 空字符串 = 未配置；脚本会据此判断走哪条路
# =============================================================================

# -----------------------------------------------------------------------------
# 一、路径
# -----------------------------------------------------------------------------
# 产物根目录：每条视频一个子目录（meta.json / summary.md / transcript.*）
# 相对路径按项目目录解析；也可以填绝对路径
OUTPUT_DIR="videos"

# 缓存目录：下载的音频、临时字幕、ASR 中间文件，可随时清空
# 相对路径按项目目录解析
CACHE_DIR="cache"


# -----------------------------------------------------------------------------
# 二、B站凭据（私密）
# -----------------------------------------------------------------------------
# 只读功能至少要 SESSDATA；其余留空也能跑，只是更容易触发 412 风控。
# 获取方式：电脑浏览器登录 bilibili.com → F12 → Application → Cookies → bilibili.com
#
# 推荐用法：整段粘贴
#   把浏览器里的 Cookie 整段贴进下面引号里即可，程序会自动截取所需的
#   SESSDATA / bili_jct / DedeUserID / buvid3 / buvid4。
#   取法：电脑登录 bilibili.com → F12 → Network → 任一请求 → Request Headers → Cookie
#   粘贴后，下面的分字段留空即可；用 `bili config` 保存时会自动把它们清空，
#   保证「只有一个来源」，不会出现改了整段却忘了改分字段。
BILI_COOKIE=""

# 分字段写法（可选，BILI_COOKIE 为空时才生效）
#   BILI_SESSDATA   登录态本体，必需
#   BILI_BILI_JCT   CSRF token，只读可留空
#   BILI_DEDEUSERID 用户 ID，建议填
#   BILI_BUVID3     设备指纹，建议填，能降风控
#   BILI_BUVID4     同上，可留空
#
# 提醒：这些值等同于账号访问权，泄露等于被盗号。不要贴群、不要提交。
BILI_SESSDATA=""
BILI_BILI_JCT=""
BILI_DEDEUSERID=""
BILI_BUVID3=""
BILI_BUVID4=""
# B站接口重试次数（412 风控、-504 超时都会退避重试）；命令行 --retries N 可覆盖
BILI_RETRIES="2"


# -----------------------------------------------------------------------------
# 三、LLM（用于把字幕重写成自己的总结；官方 AI 总结不需要它）
# -----------------------------------------------------------------------------
# 1 = 启用，0 = 关闭。关闭时只输出 B站官方摘要。
LLM_ENABLE=1

# OpenAI 兼容端点。示例：
#   OpenAI        https://api.openai.com/v1
#   DeepSeek      https://api.deepseek.com/v1
#   通义/DashScope https://dashscope.aliyuncs.com/compatible-mode/v1
#   本地 Ollama    http://127.0.0.1:11434/v1
LLM_BASE_URL="https://api.openai.com/v1"

# API Key（私密）。本地服务随便填个占位符即可。
LLM_API_KEY=""

# 模型名，例如 gpt-4o-mini / deepseek-chat / qwen-plus
LLM_MODEL=""

# 采样温度：0 最稳，0.7 最发散。总结建议 0.2–0.4。
# 注意：思考模式下 DeepSeek 会忽略这个值（不报错，也不生效）。
LLM_TEMPERATURE="0.3"

# 单次回复的最大 token 数。思考模式下思维链也占额度，别设太小（建议 ≥4096）。
LLM_MAX_TOKENS="2048"

# 单次请求超时（秒）
LLM_TIMEOUT="180"
# 网络错误（断连 / 超时 / 502）重试次数，指数退避 2s、4s；4xx 不重试
LLM_RETRIES="2"

# 输出结构预设（决定"长什么样"；比写一句自由描述的风格可靠得多）
#   brief      速读卡：一句话 + 3–6 条 + 值不值得看（默认；条数随内容，≤320 字）
#   notes      完整笔记：结论 / 讲了什么 / 关键细节 / 适用边界
#              不设字数上限，按视频实际信息量完整记录；长视频自动分块提取再合并
#   comment    评论区复习版：加粗数字分点，保留论证链与类比，适合看完后查漏补缺
#   narrative  短文：3–5 段连贯叙述，不用列表
#   qa         问答卡：题数随视频结构（通常 3–10 题）+ 一页速记
LLM_MODE="brief"

# 附加风格要求（可空）：只写语气/用词层面的偏好，例如"口语化一点，别用赋能这类词"。
# 不要在这里写结构要求（如"分段标注时间戳"），结构由 LLM_MODE 决定。
LLM_STYLE=""

# 官方已经提供 AI 总结时，是否再用你自己的 LLM 总结一版
#   ask    每次询问（默认）
#   always 直接跑：官方 summary.md 与自己的 summary_llm.md 并存
#   never  只用官方总结
# 命令行可单次覆盖：bili BV1xxx --llm / --no-llm
LLM_ON_OFFICIAL="ask"

# ---- 思考模式 ----
# auto = 不发思考相关字段，跟随服务端默认
#        （DeepSeek deepseek-flash 默认开启，强度 high）
# on   = 显式开启
# off  = 显式关闭；摘要/改写这类任务关掉更快、更省 token，也更不容易跑偏
LLM_THINKING="auto"

# 思考强度：留空 = 不发。DeepSeek 支持 low / high / max。
# 注意 medium、minimal 会被服务端静默映射为 high / low，实际只有三档。
LLM_REASONING_EFFORT="high"

# 厂商私有字段兜底：原生 JSON，会原样合并进请求体。常用写法：
#   DeepSeek    {"thinking": {"type": "enabled"}}
#   Qwen / GLM  {"enable_thinking": true}
#   自定义预算   {"thinking_budget": 4096}
# 留空即可，上面两个开关已覆盖常见情况。
LLM_EXTRA_BODY=""

# 字幕过长时按块摘要再合并：每块字符数 / 每块摘要目标字数
# 直读阈值：字幕字数不超过它，就用一次调用直读全文（不分块），
# 全局连贯最好；超过才按 LLM_CHUNK_CHARS 分块压缩。
# 按所用模型的上下文设置：128K token 的模型建议 ≤150000，
# 1M token 的模型可设到 600000。设得过大，接口会直接报上下文超限。
LLM_DIRECT_MAX_CHARS="500000"
LLM_CHUNK_CHARS="6000"
LLM_CHUNK_SUMMARY_CHARS="400"


# -----------------------------------------------------------------------------
# 四、ASR（语音转文字：视频没有字幕时用）
# -----------------------------------------------------------------------------
# 1 = 启用，0 = 关闭。关闭时遇到无字幕视频只提示，不转写。
ASR_ENABLE=0

# 引擎类型：
#   local  本地二进制，例如 whisper.cpp 的 whisper-cli
#   cloud  云端 HTTP 接口（OpenAI /audio/transcriptions 兼容）
ASR_ENGINE="local"

# 识别语言：zh / en / ja ……
ASR_LANG="zh"

# ---- local 引擎 ----
# whisper.cpp 可执行文件路径。留空则按 PATH 里的 whisper-cli 查找。
ASR_BIN=""

# ggml 模型路径，例如 models/ggml-base-q5_0.bin
ASR_MODEL_PATH=""

# 自定义命令模板（优先级最高）。留空则用上面的 whisper-cli 默认命令。
# 占位符：{audio}=16k 单声道 wav 路径，{out}=输出文件前缀，{lang}=识别语言
# 例：whisper-cli -m models/ggml-base-q5_0.bin -f {audio} -l {lang} -otxt -of {out}
ASR_CMD=""

# ---- cloud 引擎 ----
# OpenAI 兼容的转写端点，例如 https://api.openai.com/v1
ASR_BASE_URL=""

# 云端 ASR 的 Key（私密，可与 LLM 的不同）
ASR_API_KEY=""

# 云端模型名，例如 whisper-1 / gpt-4o-mini-transcribe
ASR_MODEL="whisper-1"

# 转写请求超时（秒），长音频要放大
ASR_TIMEOUT="900"


# -----------------------------------------------------------------------------
# 五、行为开关
# -----------------------------------------------------------------------------
# 无字幕时是否自动转写（1=直接转，0=先问）。建议 0，避免长视频卡住。
AUTO_ASR=0

# 转写后是否保留 16k wav 音频（1=留，0=删）。wav 很占空间。
KEEP_AUDIO=0

# 调试输出（1=打印每一步的接口调用）
VERBOSE=0
