# bili-summary

将 B 站视频整理为可读文本的命令行工具。

优先读取站方提供的 AI 总结与分段提纲；若该视频没有官方总结，则回退到字幕轨，
交由 LLM 按预设结构重写；视频既无总结也无字幕时，可选地调用 ASR 生成转写。

## 特性

- **零第三方依赖**：仅使用 Python 标准库与 bash
- **凭据与代码分离**：真实配置 `config.sh` 不进入版本库，仓库只保留空模板
- **双重来源**：官方 AI 总结（摘要 / 提纲 / 字幕），字幕轨兜底并做覆盖率校验
- **四种输出结构**：速读卡、完整笔记、短文、问答卡
- **可选 LLM**：兼容任意 OpenAI 风格端点，支持思考开关与思考强度
- **可选 ASR**：本地 whisper.cpp、云端转写接口，或自定义命令
- **可交互亦可脚本化**：菜单操作与子命令并存

## 环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | 3.9+ | 仅标准库 |
| bash | 4.0+ | 入口脚本 |
| git | 任意 | 可选，用于版本管理 |
| ffmpeg | 任意 | 仅 ASR 流程需要 |

## 安装

```bash
git clone <repository-url> bili-summary
cd bili-summary

# 首次运行会由模板生成 config.sh
bash bili.sh
```

随后填写配置，二选一：

```bash
# 交互式
bash bili.sh config

# 或直接写入单项
bash bili.sh config set BILI_COOKIE "SESSDATA=...; bili_jct=...; DedeUserID=..."
```

可选：将入口加入 shell 配置，便于在任意目录调用。

```bash
# ~/.bashrc
alias bili='bash /path/to/bili-summary/bili.sh'
```

> 若文件系统不支持执行位，使用 `bash bili.sh` 调用入口脚本。

## 使用

```bash
bili                          # 交互菜单
bili BV1xxxxxxxxx             # 总结指定视频
bili BV1xxxxxxxxx --llm       # 官方总结之外，再用自己的 LLM 总结一版
bili BV1xxxxxxxxx --no-llm    # 只保留官方总结，不调用 LLM
bili BV1xxxxxxxxx --mode notes  # 指定本次输出结构（产物按模式分别保存）
bili BV1xxxxxxxxx --mode comment # 评论区复习版，适合看完后查漏补缺
bili BV1x BV2y BV3z           # 批量总结（空格/逗号分隔，自动去重）
bili BV1x BV2y --llm          # 批量时统一用自己的 LLM 总结
bili BV1x BV2y --jobs 2       # 批量并发（1-4，默认 1）
bili BV1x BV2y --pages 1-2 --jobs 2   # 批量 + 分P + 并发
bili BV1xxxxxxxxx --json | python3 -m json.tool   # 机器可读输出
bili BV1xxxxxxxxx --retries 0                     # 本次不重试（默认 2 次）
bili BV1xxxxxxxxx --all-p                         # 处理全部分P
bili BV1xxxxxxxxx --page 2                        # 只处理 P2
bili BV1xxxxxxxxx --pages 1,3-5                   # 指定多个分P
bili https://b23.tv/xxxxxxx   # 支持完整链接与短链
bili config                   # 交互式修改配置
bili config list              # 查看配置（密钥脱敏）
bili config set KEY VALUE     # 修改单项
bili doctor                   # 环境自检
```

`summarize` 目标支持 BV 号、完整链接、`?p=2` 分 P 参数与 `b23.tv` 短链。

批量时按顺序逐个处理：单个失败不会中断后面的，重复目标自动去掉，结尾汇总成功与失败。
LLM 是否启用只问一次（或用 `--llm` / `--no-llm` 直接指定），不会每个视频都弹一次询问。

`--jobs N`（1-4，默认 1）并发处理批量任务（一个任务 = 一个视频，或一个分 P）；
每个任务的完整输出写在 `cache/logs/<时间>-<序号>.log`，主进程只打印进度与结果。
失败的任务不中断其余任务，`--json` 的结果仍按输入顺序排列。

加 `--json` 时 stdout 只输出一个 JSON 对象，进度与错误全部走 stderr，单条与批量结构一致：

```json
{
  "ok": true, "generated_at": "...", "mode": "notes", "count": 2,
  "results": [{
    "target": "BV1...", "ok": true, "bvid": "BV1...", "title": "...",
    "outdir": "...", "duration": 812, "has_summary": false,
    "has_transcript": true, "chapters": 8, "pages": 1,
    "summary_path": "", "transcript_path": "...", "transcript_ts_path": "...",
    "llm_path": ".../summary_llm_notes.md", "reason": "",
    "exit": 0, "elapsed_sec": 12
  }]
}
```

失败条目也会出现（`ok=false`、`exit` 为实际退出码）。

`--retries N` 同时覆盖 LLM 与 B站接口的重试次数：默认 2，`0` 表示不重试；
非法值在参数解析阶段直接报错。B站接口返回 `-504`（服务调用超时）也会按同样的次数重试。

多 P 视频的产物按“一个视频一个目录、P 放子目录”组织：

```
videos/<标题>_<BV>_<时间>/
├── video.json          # 标题、BV、全部分P 列表
├── P1/
│   ├── summary.md
│   └── transcript_ts.txt
└── P2/
```

单 P 视频保持原有平铺结构，不变。

交互菜单里选「1) 总结一条视频」时，遇到多 P 会先问一次：

```
检测到 37 个分P
1) 只处理 P1
2) 全部分P
3) 指定页码（如 1,3-5）
```

命令行批量可以与分 P 选择组合：`bili BV1x BV2y --pages 1-2` 会展开成
“目标 × 分 P”的任务队列，再配合 `--jobs` 并发执行。

交互菜单的「批量总结」也会询问分 P 方式：

```
1) 不展开，每个视频只处理默认页
2) 全部分P
3) 指定页码（如 1,3-5）
```

### 交互菜单

直接运行 `bili` 进入菜单：

1. **总结一条视频**：输入目标 → 选总结模式 → 选重试次数 → 显示预检（标题/官方总结/字幕/分P/章节）→ 问是否用 LLM
2. **批量总结**：粘贴多个目标 → 选分P方式 → 选模式 → 选重试次数 → 选并发数 → 执行

菜单里的选择只影响本次运行，不写回 `config.sh`。

### 总结来源与 LLM 的三种控制方式

官方总结与自己生成的总结可以并存，以下三种方式任选：

```bash
# 1) 单次：命令行参数，只影响这一次
bili BV1xxxxxxxxx --llm       # 官方总结之外，再生成 summary_llm_<模式>.md
bili BV1xxxxxxxxx --no-llm    # 只用官方总结，不调用 LLM

# 2) 长期：写入配置（ask / always / never）
bili config set LLM_ON_OFFICIAL ask      # 每次询问（默认）
bili config set LLM_ON_OFFICIAL always   # 有官方总结也直接再跑一版
bili config set LLM_ON_OFFICIAL never    # 只用官方总结

# 3) 交互：在菜单里逐项修改
bili config                              # 选择「官方总结后是否再跑 LLM」
```

优先级：`--llm` / `--no-llm` 高于 `LLM_ON_OFFICIAL`，`LLM_ON_OFFICIAL=ask` 时才会交互询问。

每种模式的产物单独保存（`summary_llm_brief.md`、`summary_llm_notes.md` 等），
对同一视频跑多个 `--mode`，结果会累积而不是互相覆盖；重跑同一模式只更新对应文件。

### 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 2 | 视频不存在或链接无法解析 |
| 3 | 未登录或凭据失效 |
| 4 | 该视频无官方总结（可能仍有字幕） |
| 5 | 网络错误或触发风控 |
| 6 | LLM 未配置 |
| 7 | LLM / ASR 调用失败 |

## 输出

每条视频在 `videos/<标题>_<BV号>_<抓取时间>/` 下独立成目录，例如：

```
videos/唬人黑话 1-Skill就是个文本文件_BV1Zw1vzoE7p_20261205-1310/
```

命名规则：

- 标题截取前 60 字，`/ \ : * ? " < > |` 等非法字符替换为空格；
- 时间为抓取时刻，格式 `YYYYMMDD-HHMM`；
- 同一 BV 重复运行时**复用已有目录**并覆盖更新，不会产生多份；
- 旧版 `videos/<BV号>/` 目录仍会被识别并复用。

目录内文件：

| 文件 | 内容 |
|---|---|
| `summary.md` | 官方 AI 总结：摘要、分段提纲、时间戳 |
| `transcript.txt` | 逐句字幕纯文本 |
| `transcript_ts.txt` | 每行带 `[mm:ss]` 的字幕，供 LLM 引用时间 |
| `transcript.srt` | 带时间轴的 SRT |
| `summary_llm_<模式>.md` | 由 LLM 生成的总结，按模式分别保存、互不覆盖 |
| `chapters.json` | 视频自带章节（有则抓取），供 LLM 作为结构参考 |
| `meta.json` | 接口原始返回，便于排查 |
| `result.json` | 本次运行的机读结果 |

## 配置

全部配置集中于 `config.sh`，共五组，逐项附有注释：

| 分组 | 主要配置项 |
|---|---|
| 路径 | `OUTPUT_DIR`、`CACHE_DIR`（相对路径按项目目录解析） |
| B站凭据 | `BILI_COOKIE`（整段粘贴）、`BILI_SESSDATA` 等分字段 |
| LLM | `LLM_ENABLE`、`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`、`LLM_MODE`、`LLM_ON_OFFICIAL`、`LLM_THINKING`、`LLM_REASONING_EFFORT`、`LLM_EXTRA_BODY` |
| ASR | `ASR_ENABLE`、`ASR_ENGINE`、`ASR_BIN`、`ASR_MODEL_PATH`、`ASR_CMD`、云端地址与密钥 |
| 行为 | `AUTO_ASR`、`KEEP_AUDIO`、`VERBOSE` |

### Cookie

推荐整段粘贴，无需手动拆分字段：

```bash
bili config set BILI_COOKIE "SESSDATA=...; bili_jct=...; DedeUserID=...; buvid3=..."
```

支持单行、多行、带 `Cookie:` 前缀、带引号等形态。程序按 `;` 切分，提取
`SESSDATA / bili_jct / DedeUserID / buvid3 / buvid4`，值中的百分号转义保持原样。

保存整段 Cookie 后，分字段会被自动清空，以保证单一数据来源。
`bili config list` 末尾会显示识别结果，例如：

```
已识别凭据：SESSDATA(222字符) · bili_jct(32字符) · DedeUserID(16字符) · buvid3(46字符)
```

### 总结结构（`LLM_MODE`）

输出结构由预设决定，而非自由描述的风格文本。

| 模式 | 形态 | 长度 | 产物 |
|---|---|---|---|
| `brief` | 速读卡：一句话 + 3–6 条（随内容）+ 值不值得看 | 按时长收缩，上限 320 字 | `summary_llm_brief.md` |
| `notes` | 完整笔记：结论 / 讲了什么 / 关键细节 / 适用边界 | **不设上限**，按视频信息量完整记录 | `summary_llm_notes.md` |
| `comment` | 评论区复习版：加粗数字分点，保留论证链、类比与预告 | 按片长 600–1800 字 | `summary_llm_comment.md` |
| `narrative` | 3–6 段连贯短文，不使用列表 | 按时长收缩，上限 800 字 | `summary_llm_narrative.md` |
| `qa` | 问答卡：题数随视频结构（通常 3–10 题）+ 一页速记 | 按时长收缩，上限 600 字 | `summary_llm_qa.md` |

各模式的条数、题数、段数均由视频内容决定，并叠加片长约束，避免短视频被写成清单：

- `brief`：5 分钟以内最多 4 条，20 分钟以内 3–5 条，长片最多 6 条
- `qa`：10 分钟以内 3–6 题，长片按独立要点出题，最多 10 题
- `comment`：3–8 点，按论证结构分点；保留类比、反例与下期预告
- `narrative`：3–6 段，按转折自然分段
- 字数上限只用于防止扩写，不规定实际篇幅，且随片长放宽（如 `brief` 从 320 增至 640）

`notes` 不限制字数与条数：视频包含多少独立论点、步骤与例子，就记录多少。

长视频有两种处理路径：

- 字幕不超过 `LLM_DIRECT_MAX_CHARS`（默认 50 万字）时，一次直读全文生成，
  全局结构与因果关系最完整
- 超过阈值才分块提取再合并：有章节且字幕带时间戳时，优先按章节边界切，
  每段带上章节名压缩，合并时保留章节层次；否则按 `LLM_CHUNK_CHARS`（默认 6000 字）切
- 阈值按模型上下文设：128K token 的模型建议 ≤15 万字，1M token 可设到 60 万字；
  设大了接口会直接报上下文超限

其余模式按视频时长计算预算，避免短视频被扩写。

视频自带章节（站方或 UP 主标注）会通过 `player/wbi/v2` 抓取，存为 `chapters.json`。
`notes`、`comment`、`narrative` 会把这些章节作为结构骨架传给模型：按章节顺序组织，
标题可改写但不合并、不重排；`brief` 与 `qa` 不受影响。章节与字幕冲突时以字幕为准。

选择建议：

- `brief`：还没看，想 30 秒决定值不值得看
- `comment`：刚看完，想快速回忆论证过程
- `notes`：准备存档或二次引用，要求不漏点

`LLM_STYLE` 仅用于语气与用词层面的附加要求（例如"口语化一些"），
结构要求应通过 `LLM_MODE` 表达。

调用 LLM 时遇到断连、超时或 429/5xx，会自动重试（默认 2 次，间隔约 2 秒、4 秒）；
4xx（密钥错误、参数错误）不重试，直接报错。

### 官方总结与自有总结

官方 `summary.md` 与自己的 `summary_llm_<模式>.md` 是独立产物，可以并存；
同一视频的不同模式各存一份，互不覆盖：

| 场景 | 行为 |
|---|---|
| 有官方总结、有字幕 | 默认询问；同意后基于带时间戳的字幕重写，官方文件保留 |
| 有官方总结、无字幕 | 同意后以 `summary.md` 本身为输入重写 |
| 无官方总结、有字幕 | 默认询问；同意后用字幕生成 |

控制方式（命令行参数、配置项、交互菜单）见
[总结来源与 LLM 的三种控制方式](#总结来源与-llm-的三种控制方式)。

补充说明：`LLM_ON_OFFICIAL` 只约束「已有官方总结」的情况；`--llm` / `--no-llm`
对所有情况生效。无官方总结、仅有字幕时，默认仍是询问，行为不变。

### 思考开关与强度

| 配置 | 取值 | 说明 |
|---|---|---|
| `LLM_THINKING` | `auto` / `on` / `off` | `auto` 不发送字段，跟随服务端默认；`off` 适合摘要类任务 |
| `LLM_REASONING_EFFORT` | 空 / `low` / `high` / `max` | 留空表示不发送 |
| `LLM_EXTRA_BODY` | JSON | 厂商私有字段，原样合并进请求体 |

以 DeepSeek 为例：

- 思考模式默认开启，默认强度为 `high`
- 开关字段为 `thinking: {"type": "enabled" | "disabled"}`，强度字段为 `reasoning_effort`
- 服务端会将 `medium`、`minimal` 静默映射为 `high`、`low`，实际只有三档
- 思考模式下 `temperature` 不生效，且不会报错

摘要类任务建议关闭思考，速度与成本更优。

若思考把 `max_tokens` 全部占满、正文为空，工具会自动关闭思考重试一次，并在终端提示；重试仍为空才报错。

其他厂商可通过 `LLM_EXTRA_BODY` 适配，例如：

```bash
bili config set LLM_EXTRA_BODY '{"enable_thinking": true}'
```

## 数据来源与限制

数据来自站方接口 `x/web-interface/view/conclusion/*`，需要有效登录态：

- `model_result.summary`：整体摘要
- `model_result.outline[]`：分段提纲
- `model_result.subtitle[]`：逐句字幕

已知限制：

| 现象 | 说明 |
|---|---|
| 匿名访问 | 返回 `-101`，必须提供登录凭据 |
| 并非每条视频都有总结 | 先查询 `conclusion/judge`，`judge=0` 通常表示不支持 |
| 转载视频常无字幕 | 站方未对转载内容生成字幕时，只能走 ASR |
| 字幕错轨 | 未签名接口可能返回无关字幕；本工具仅采信签名接口列出的轨道，并要求覆盖率 ≥15% |
| 官方摘要不可定制 | 需要自定义结构时使用 LLM 重写 |

## ASR（可选）

仅处理无字幕视频，三种方式任选其一。

**本地 whisper.cpp**

```bash
git clone https://github.com/ggml-org/whisper.cpp
cd whisper.cpp && cmake -B build && cmake --build build -j

bili config set ASR_ENABLE 1
bili config set ASR_BIN /path/to/whisper-cli
bili config set ASR_MODEL_PATH /path/to/models/ggml-base-q5_0.bin
```

**云端接口**

```bash
bili config set ASR_ENGINE cloud
bili config set ASR_BASE_URL https://api.openai.com/v1
bili config set ASR_API_KEY sk-xxx
bili config set ASR_MODEL whisper-1
```

**自定义命令**

```bash
bili config set ASR_CMD 'my-asr --in {audio} --out {out} --lang {lang}'
```

占位符：`{audio}` 为 16 kHz 单声道 wav，`{out}` 为输出文件前缀，`{lang}` 为识别语言。

若下载音频返回 `HTTP 403`：这是 B站 CDN 的防盗链或地区限制，接口解析本身已成功；
换网络或代理后重试，与 ASR 配置无关。

## 安全说明

1. `config.sh` 已列入 `.gitignore`，不会进入版本库；仓库只跟踪 `config.example.sh`。
2. 文件权限取决于所在文件系统。部分挂载点不支持 `chmod`，配置可能被同机其他程序读取。
3. 不建议将整个项目目录同步至云盘或对外分享；更换设备前应删除 `config.sh`。
4. 凭据泄露等同于账号访问权泄露，请及时在站方退出登录并重新获取。

## 回归测试

全部使用 bash 与 Python 标准库，不联网、不读写真实的 `config.sh` 与 `videos/`：

```bash
bash tests/regress.sh                      # 50 条断言，约 2 分钟
python3 tests/check_notes_ts.py --detail   # 核对 notes 时间戳与字幕对应
```

`tests/regress.sh` 在临时目录里复制一份入口脚本，用 `tests/stubs/` 的替身替换
`bili_api.py` 与 `summarize.py`，覆盖：

- 参数校验退出码 2；`--json` 字段与失败条目
- `--llm` 成功 / 失败退出码，模式传递，`llm_path`
- 批量分P展开失败（串行与 `--jobs 2`）
- `ask` 默认值 `[y/N]` / `[Y/n]`；批量与单条的 LLM 偏好传递
- PTY 下多 P 选择（全部分P / 指定页码）与 `--json` 去重
- 菜单 3 修改配置后的 `load_config` 重载

`tests/check_notes_ts.py` 只读本地产物，检查 `summary_llm_notes.md` 里的每个
时间戳是否能在同目录 `transcript_ts.txt` 中找到精确对应的字幕行。

## 项目结构

```
bili-summary/
├── bili.sh              # 入口：菜单与子命令
├── config.example.sh    # 配置模板（入库）
├── config.sh            # 真实配置（忽略）
├── .gitignore
├── bin/
│   ├── cfg.py           # 配置读写与交互编辑
│   ├── cookieutil.py    # Cookie 解析
│   ├── bili_api.py      # 官方总结、提纲与字幕
│   ├── bili_audio.py    # 音频获取与转码
│   ├── asr.py           # 转写调度
│   └── summarize.py     # LLM 总结
├── tests/
│   ├── regress.sh       # 回归测试（不联网，用 stub 替换网络与 LLM）
│   ├── check_notes_ts.py # 核对 notes 时间戳与字幕对应
│   ├── pty_drive.py     # 在伪终端里驱动交互流程
│   └── stubs/           # bili_api.py / summarize.py 测试替身
├── videos/              # 产物（忽略）
└── cache/               # 缓存（忽略）
```

## 待办

- [ ] ASR 全流程实测与文档
- [ ] 合集与多 P 批量处理
- [ ] `--json` 机读输出

## 许可证

本项目采用 [MIT 许可证](LICENSE)。

Copyright (c) 2026 vkyihj
