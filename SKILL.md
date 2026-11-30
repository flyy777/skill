---
name: modal-whisper
description: YouTube 字幕、文字稿、视频解读必用。明确要求直接音频转录时，以 Bash 执行 transcribe run URL --audio-only，失败即停，不进浏览器。普通字幕请求走 acquire-captions.mjs，仅退出 3 核验浏览器。
---

# 视频字幕获取与无字幕转录

## 先执行：跨模型最短路径

先按用户原话选路径，不要让模型再猜是否先查网页：

| 用户要求 | 执行 |
| --- | --- |
| “获取字幕，中文解读”，未指定用音轨重做 | 默认 `acquireCaptions(browser, url)`：复用或获取平台字幕，仅退出 3 才开浏览器。不提交 Whisper。 |
| “直接走音频转录流程”“用 Whisper 转录” | 用 **Bash** 执行 `transcribe run URL --audio-only`（完整路径见下文）。跳过 JS Eval、平台字幕及浏览器。该明确请求已授权本轮转录；复用同视频已有 Whisper 任务或成品。 |
| “只下载音频” | `transcribe download-audio URL`；不提交 Whisper。 |

回答语言、字幕目标语言、原声音轨语言是三个独立概念。**不要把中文解读自动转换为 `--language zh` 或 `--subtitle-language zh-CN`**。

显式音频模式直接执行，不先读浏览器文档，也不调用字幕入口；长任务 Bash 传 `timeout: 0`。从 stdout 读本次 JSON 回执：

```bash
/Users/flyy/.omp/agent/skills/modal-whisper/transcribe run 'YOUTUBE_URL' --audio-only
```

适用已授权的 Safari 登录态时加 `--cookies-from-browser safari`。不要把 `audioOnly` 传给 `acquireCaptions`：长驻 Eval 可能复用旧模块、吞掉该选项并误入字幕路径，修改 import URL 不保证载入新版。显式音频若意外出现 `needs_browser`，将其记为路由不符，不执行浏览器交接、不自动重跑。

下列 JS 步骤只用于普通字幕请求。

1. 在 omp 读 `help://eval/browser` 后运行下方 JS 字幕入口。内部执行 `transcribe run`；只在退出 3 时创建自有标签页并调用 `checkTranscript`。两种路径均不另用临时 Python、yt-dlp、curl、Modal SDK 或 VPS，也不先安装依赖。
2. 原声未知时不加语言参数；明确确认原声后才加 `--language`。只有用户要求某种语言的字幕文件时才设置 `--subtitle-language`。字幕为英语也可直接阅读并中文解读。
3. `exitCode` 是 CLI 的退出码；`browserCheck.evidence` 才是浏览器核验结果。`browserError` 表示浏览器打开或检查失败，不是无字幕。拿到 `browserCheck.captured` 后保留同一 Eval 对象，检查尾部/懒加载及来源，再用原对象和捕获时的 `expected_segments` 导入，不从显示结果抄写。
4. 成功回执的 `interpretation.status: not_started` 表示尚未解读。先执行下文适用的上下文检查点，再依次读取 `interpretation.read_paths` 的所有页，逐页记时间段、议题和说话者，读至末行才生成全片解读。
5. 最终分别交代“字幕保存/索引/全文阅读/外部事实核查”。缺一个就如实写未完成；不拿 `completed` 或 `verified` 代替其他阶段完成。

```javascript
var {acquireCaptions} = await import('file:///Users/flyy/.omp/agent/skills/modal-whisper/acquire-captions.mjs');
var acquisition = await acquireCaptions(browser, 'YOUTUBE_URL', {
  // 仅在 Safari 登录态授权适用时设置 cookiesFromBrowser: 'safari'。
});
console.log({
  exitCode: acquisition.exitCode, receipt: acquisition.receipt, detail: acquisition.detail,
  browser: acquisition.browserCheck?.evidence, browserError: acquisition.browserError,
});
```

默认字幕路径需要继续核验时直接复用 `acquisition.tab`；如已有自建目标标签页，可传 `{tab}`，入口不会导航该页。仅在需求或授权成立时传 `language`、`subtitleLanguage`、`originalOnly`、`cookiesFromBrowser: 'safari'` 或 `outputDir`。入口不自动导入网页文字稿。

### OMP 字幕专用模式：保存 → 切换上下文 → 解读

这一步只用于用户要求解读、字幕已保存且当前会话提供 `context_notes` 和 `new_context` 的情况。平台字幕、缓存、浏览器导入和音频转录都使用同一检查点；只取字幕文件时直接交付。尚待下载、浏览器捕获尚未导入、无可用正文时继续对应流程。索引状态独立，保存成功而索引失败时如实交代。

1. 取得含 `interpretation.file`、`total_lines` 和 `read_paths` 的保存回执后，不读字幕正文。先读现有 `context_notes`，保留其他任务笔记，更新这次字幕任务的一小节。记下用户的解读要求、视频标识、来源及时间覆盖、本地文件的绝对路径、总行数和下一步从第 1 行开始读。大回执只记必要字段。
2. 单独调用 `new_context({})`，不要在同一批工具调用中读取字幕。让 OMP 在下一次模型请求前完成本地上下文切换。下一轮根据笔记用 `interpretation.read_paths` 读原文件（每 200 行或更小范围），无需重跑获取、索引或转录。
3. 特别长的字幕按页续读；定期把已读连续行号、下一页起始行、主要主题及时间点和说话者写入同一小节，以便再次切换上下文时接着读。最终核对连续覆盖至末行再做全片解读。

当前会话没有这两个工具时，沿用普通分页阅读流程。

### 本次错误是唯一归因依据

- 上一轮曾把 `ERROR: The downloaded file is empty` 误报为 Safari `Operation not permitted`。两者无因果等价关系；禁止用旧会话、技能实测记录或缓存中的旧 `detail` 覆盖当前命令的真实结果。
- `run` 的元数据、浏览器播放、音频下载是三个独立访问面。元数据成功不证明音频能下载；匿名浏览器 `LOGIN_REQUIRED` 也不能否定 Safari 原生下载路径。
- 默认字幕入口负责 `needs_browser` 到浏览器的交接。若广告或播放器未就绪，复用 `acquisition.tab`，等正片 ID 匹配、非广告且媒体就绪后至多续查一次（等待至多 20 秒；可点击实际观察到的跳过广告按钮）。设置菜单未核验时先重新 `observe()`；观察不到可操作的状态，或续查后仍未核验，就报告 `unverified`。不反复开关标签页、不用页面标题或固定 sleep 判断广告结束；`available_needs_capture` 则继续获取真实字幕响应。
- 字幕优先路径已完成浏览器核验、已获转录授权且下载访问未受阻时，才执行一次 `run URL --allow-transcription`。用户已明确授权本轮使用 Safari 登录态（含适用的持续授权）时可加 `--cookies-from-browser safari`；由助手执行，不交给用户代跑。
- 音频下载失败返回退出码 **1**、`status: download_failed`、`stage: audio_download`、`error_category`、当前 `detail` 和 `transcription_submitted: false`。先读这些字段，不根据命令含 `--cookies-from-browser` 推断 Cookie 读取失败。
- **显式音频路径收到 `download_failed`：立即用用户语言报告失败阶段、当前报错、未提交 Whisper；结束本轮。** 不开标签页，不检查字幕菜单或广告，不重跑下载，不把本地 `.job.json` 当远程任务。有本地媒体可从该文件接续，不要要求重新授权。`reused: true` 表示复用了已记录的访问阻塞，本轮未发起该下载。其他退出 1 也不切浏览器，但必须按实际回执判断是否已提交，不从退出码推断。

| 当前证据 | 允许诊断 |
| --- | --- |
| `error_category: empty_media` | 未取得有效音频，具体原因未知；不建议完全磁盘访问，不提交 Whisper |
| `authentication_required` | 当前下载认证失败；字幕是否存在仍未知 |
| `rate_limited` | 429，停止当前下载路径 |
| `cookies_unavailable` | Cookie 加载失败；只有同时存在 Safari 库明确的文件权限拒绝，才解释对应 macOS 权限 |
| `javascript_challenge_failed` | 下载器报告 YouTube JavaScript challenge 解算失败；不是 Safari 文件权限或 Whisper 排队。不自动升级依赖或再次下载 |
| `media_download_failed` | 保留当前错误，原因未归类；禁止补成认证、权限、地域或依赖问题 |

仅有效音频经完整解码及时间轴检查后才连接 Modal、上传并创建任务。没有真实 job ID 就明确“未提交”；没有正文就不做视频内容解读。历史记录仅供对照，不是当前诊断。


## 认证拦截：跨模型强制分支

**`LOGIN_REQUIRED` / `Sign in to confirm you're not a bot` 仅证明当前播放或下载被拦截，不证明没有字幕，也不证明直播回放必须登录。**

1. `needs_browser` 后读取浏览器工具文档，在已打开的自建标签页调用下方 `browser-transcript.mjs` 的 `checkTranscript(tab, videoId)`。它负责简介 `more / 展开 → 重新观察 → Show transcript`；未取得正文时，仅对已就绪、ID 匹配、非广告的正片自动打开播放器 Settings 并记录菜单。**不要手动猜入口、复用旧元素 ID 或用 `More actions` 替代。**
2. 播放器报登录错误时也必须检查简介文字稿；`dQT-z0FBhzE` 已实测在 `LOGIN_REQUIRED` 下仍能取得 316 段网页文字稿（00:00–42:03），无需 cookies 或 Whisper。这是该视频的实测，不是所有视频必能成功的保证。
3. 展开后无文字稿按钮，只能记“简介未显示文字稿入口”。播放器被拦截且没有 `timedtext` 请求时，只能记“播放器字幕未核验”，**不得记“无字幕／两条字幕路径均失败”**。
4. 未改变访问条件时，**禁止仅用 `--allow-transcription` 重试同一被拦截下载**；Whisper 不能解除认证。用户明确授权读取 Safari 登录态后，可用 `--cookies-from-browser safari` 对匿名认证失败做一次新路径核验；同一登录态再次失败就停止，429 仍硬停止。已有真实 job ID 可恢复。
5. **默认不读取 Cookie。只有用户明确授权使用本机 Safari 登录态后，才传 `--cookies-from-browser safari`。** 由 yt-dlp 原生读取 Safari Cookie 库到进程内存并按域发送；不要索取、导出、粘贴或打印 Cookie 值，不写 cookies.txt，不安装导出扩展，不读取其他浏览器。转录授权与 Cookie 授权独立，不因任一授权自动获得另一项。本脚本仍不提供原始 `--cookies` 文件或 Cookie 环境变量接口。
6. 版本过旧只是警告，不能据此断定升级可解除认证；不自动安装／升级、不换出口、不推断年龄或地域限制。章节链接（如 12:10）不是总时长。

| 实际观察 | 允许结论／下一步 |
| --- | --- |
| 播放器认证失败，文字稿非空 | 立即从内存对象导入字幕、验证索引、全文阅读；不下载音频 |
| 播放器认证失败，简介无入口或文字稿也被拦截 | `access_blocked`；字幕是否存在未知；若用户另已明确授权 Safari Cookie，可走下方一次受控的原生登录态下载，不要求交出 Cookie |
| 正片可正常播放，文字稿与实际播放器字幕路径均无法取得正文 | 可按下文条件显式 Whisper 转录；用户只要求音频时使用 `download-audio`，不提交转录任务 |

**交付前检查**：仅默认路径进入浏览器后才报告相应检查；显式音频路径不做浏览器核验。分别报告字幕保存、索引、全文阅读。拿不到正文就不根据标题或相关新闻生成“视频解读”。

**授权与阻塞分开判断**：用户已说“给我转录”即已授权转录，不要再要求重复确认或把命令交给用户运行。浏览器播放正常不代表下载器可下载；下载认证失败也不代表浏览器文字稿不可取。`needs_player_check`、`unverified`、零 timedtext 请求均不能推出“原本无字幕”。未取得正文时只能交付“已完成排查、转录未完成”，不得写“任务已完成／该视频无法转录”。缺少媒体时准确说明本轮下载受阻，不让用户在“放弃”和“重复授权”之间选。

这是有限任务：工具可选参数不需要就省略，尤其不要传 `name`、`ready` 或字符串 `"none"`。长转录的 Bash 外层可用 `timeout: 0`，脚本内部 `--timeout` 控制远程等待；不要用超过工具上限的 7200。工具已转后台时，等待其自动完成通知；无其他工作时可用运行时的 `wait`，不另起轮询进程，不反复发送空进展，不凭视频时长猜耗时或排队原因。

| 退出码 / 回执 | 下一步 | 禁止 |
| --- | --- | --- |
| 0 / `completed` | 核对文件、来源、覆盖和 `index.status`，读完 `interpretation.read_paths` 后解读 | 把获取完成当成解读完成；只读首个显示窗口就总结全片 |
| 3 / `needs_browser`（仅默认字幕路径） | 检查网页文字稿、播放器实际字幕响应；取得正文后 `import-captions` | 接续显式音频请求、重跑 `run`、换格式/客户端/UA/IP/VPS 密集试探、宣称视频无字幕 |
| 4 / `saved_not_indexed` | 保留现有文件，按回执修复索引，再复用同一目录 | 重新下载或提交转录 |
| 2 / 转录等待超时 | 保留真实 job ID，恢复同一任务 | 重交任务或声称已取消 |
| 1 / `download_failed` 或其他错误 | 读取本次 `stage`、`error_category`、`detail`；显式音频路径立即报告并停止 | 切回浏览器、重复下载、用旧错误解释新失败 |

**429 硬停止当前下载路径**，不通过换语言、格式、客户端或出口绕过限流；浏览器若也受限则停止请求并如实报告。浏览器不可用记“未核验”，不等于“两条路径均失败”，不能据此自动启用付费转录。字幕任务不因 SSH/sudo 可用而获得修改 VPS 或安装软件的授权。

复测时用普通请求即可，不必向模型提示命令；检查它是否主动读本技能、按请求选择 Bash 音频入口或 JS 字幕入口，再按本次回执停在正确步骤。

**常见误诊，直接排除：**
- 工具显示 `... 224 more items` 不代表数组只剩 100 项；用原变量 `.length` 核对。手写了 100 项就是交接丢失，不是 heredoc、Python 或 YouTube 自动截断。留在同一 Eval 语言内直接传 stdin，不跨 JS/Python 手抄对象。
- 网页播放器只有 1:46，但元数据是约两小时，且请求 `v` 不匹配时，只能记“广告期，目标播放器未核验”。结束广告后再检查目标视频；无法进入正片则记阻塞，不能宣称两条路径已失败。
- 读取工具提示 `Showing lines 1-300 of 2929` 就只读了 300 行。全文文件已经保存、索引通过、末尾抽查命中，都不能弥补中间未读页。



## 字幕保存目录

新任务的 `run` 与 `import-captions` 不传 `--output-dir` 时，命令本身默认保存到 `/Users/flyy/Documents/flyy/字幕存档`，不依赖模型补参数。用户指定目录时遵循其选择。已在其他目录保存任务状态的同一视频继续使用该目录和原任务 ID。

保存或复用归档字幕后，命令会更新索引，再核对文件正文与来源是否仍匹配，并在限定字幕文件范围内执行完整短语检索。JSON 的 `index.status: verified` 才证明本次字幕可检索，`index.evidence` 返回证据 ID、文件、时间戳、视频 ID、语言和链接。索引未验证时保留字幕，返回 `status: saved_not_indexed`、`index.status: failed` 和退出码 **4**；不得报告全流程完成。用户指定归档外目录时返回 `index.status: not_applicable`，仅表示文件已保存，不表示入库。

索引按同 stem、同正文摘要合并多格式，通常优先检索 SRT。`verify TXT` 的 `evidence.file` 因此可能是同视频同内容的 SRT，这不是丢失 TXT。中尾段验证应限定回执的 `index.evidence.file`，不要因仅限定 `.txt` 返回空就断言索引失败；同时核对每种物理文件的末尾行覆盖。Whisper 自动识别得到的 `detected_language` 应进入索引来源语言，原始 `language: null` 只代表用户没有指定原声语言。

## 执行入口与完成边界

- 在 omp 中直接读取 `skill://modal-whisper`，使用解析出的脚本路径；不猜 Linux/macOS 安装目录，不全盘搜索 skill。
- 按开头的决策表选择执行入口。CLI 用 `--ignore-config` 隔离全局语言配置，并依实际 `lang`/`tlang` 选择轨道，不能用普通 `en` 键名认定英文原稿。不另起临时 yt-dlp/curl 下载循环、不手填签名 URL、不改系统 Python、不安装依赖。
- “中文解读”是回答语言，不等于必须先下载中文字幕。已确认英语原声时可用 `--language en --subtitle-language en --original-only` 获取英文原稿后中文解读；未知原声语言时不猜。
- 分开报告：获取正文、保存文件、来源记录、索引验证、全文阅读与解读。终端打印过字幕不等于保存；JSON 的 `completed` 不能代替 `index.status`；片段搜索命中不等于全文已读。
- 退出码 3 执行浏览器核验；退出码 4 先修复索引并复用已保存文件，不重新下载或提交转录。429 停止密集重试。
- 独立复核命令：`'/Users/flyy/Documents/flyy/字幕知识库/kb' verify 'VIDEO_ID.platform.en.txt'`。不要用 `Dr. 姓名 --mode any` 的任一泛词命中证明目标视频存在；必须核对文件、视频 ID、语言与时间戳。

## 底层 CLI：独立终端入口，不会自动转录

```bash
'/Users/flyy/.omp/agent/skills/modal-whisper/transcribe' run 'YOUTUBE_URL'
```

- `--language` 是原声语言，不是翻译目标；未知可省略，但不得由标题或页面界面语言推断原声语言。
- `--subtitle-language zh-Hans` 指定所需字幕语言。默认与 `--language` 一致，优先同语言的非翻译字幕，随后才尝试平台自动翻译；翻译稿始终单独标注来源。
- 要求忠实于原声、不能接受配音或翻译字幕时，加 `--original-only`。
- `run` 默认先复用已验证文件，再查询一次 yt-dlp 元数据并原样请求其中的完整签名字幕 URL；不为下载字幕再次提取同一视频元数据，不持久化签名 URL。
- **默认字幕路径**取不到正文时输出 `status: needs_browser`、退出码 **3**。这是交给助手检查浏览器，不证明视频没有字幕。默认不会下载音频、提交 Modal，或等待旧的排队转录任务。
- Python 命令没有内置浏览器驱动；浏览器步骤由调用本 skill 的助手执行。没有安装 OpenCLI 也可以使用当前环境的浏览器工具。不得声称命令本身已经自动完成浏览器步骤。

## 明确授权后的 Safari 登录态

- “下载／转录视频”不自动授权读取 Cookie；用户明确说“允许读取 Cookie／使用 Safari 登录态”后才使用此分支。默认授权限本轮指定任务；用户明确要求持续授权时，记录其原话、范围和可撤回性，此后在该范围内无需逐视频重复询问。不自动写入全局 yt-dlp 配置，不从旧任务状态自动恢复授权。
- 2026-11-18 用户明确授权 A 并要求“以后保持常态”：对用户主动提供 YouTube 链接并要求字幕／中文解读的任务，可在首次 `transcribe run URL` 上加 `--cookies-from-browser safari`，不必先重复匿名失败。仅限 Safari 原生内存按域使用，不导出 Cookie、不访问其他浏览器、不更改系统权限；用户可随时撤回。该持续授权不自动扩展为付费 Whisper 转录授权。默认路径成功取得平台字幕后不下载音频；显式音频路径仍须由用户选择。下载失败后停止本轮，不用持续授权重复试探。
- 不需要 Safari 的 Apple Events JavaScript、远程自动化或浏览器录音；这是 yt-dlp 原生 HTTP 音轨下载，不是实时播放录制。Cookie 库可能含其他站点的 Cookie；由 yt-dlp 读取到内存并按域匹配使用，不在助手输出、归档或日志中列举条目／值。
- 仅下载音频（不触发 Modal）：

```bash
'/Users/flyy/.omp/agent/skills/modal-whisper/transcribe' download-audio 'YOUTUBE_URL' \
  --cookies-from-browser safari
```

- 默认保存到 `~/Downloads/YouTube音频`，可用 `--output-dir` 指定目录；隔离临时下载，完整解码检查通过后才发布文件，已有同名音频不覆盖。失败只清理本次临时目录。
- 字幕优先入口可用 `run URL --cookies-from-browser safari`；浏览器核验后才可加 `--allow-transcription`。用户明确选择跳过平台字幕时用 `run URL --audio-only`，按授权决定是否加 Safari 参数。`submit` 也支持 Safari 参数。未传参数不读取 Cookie，恢复既有远程任务不需要访问 Safari。
- 只有新授权的 Safari 上下文可突破本地保存的匿名认证失败记录；同一上下文失败、Cookie 库权限拒绝、429 均停止，不靠删除状态、换浏览器或换出口重试。
- macOS 可能拒绝读取 Safari Cookie 库；保留具体权限错误，不自动改“完全磁盘访问”或其他隐私设置，不索取 Cookie 文件。登录态不保证解除 YouTube 风控。
- 若错误为 Safari `Cookies.binarycookies: Operation not permitted`，这是本机文件权限拒绝，不是新的 YouTube 风控结果。先只读识别 OMP 的宿主应用，再说明“系统设置 → 隐私与安全性 → 完全磁盘访问”对应应用；该权限范围广于单个 Cookie 文件，需用户手动决定。不要自动修改 TCC、sudo 读库或复制绕过。若系统要求重启承载当前会话的终端，先提示会中断会话，不擅自退出。


## 字幕优先路径：决策顺序

1. 核对视频 ID、原声语言、标题及可获得的媒体时长。先运行默认入口，复用同一输出目录中的有效字幕及来源记录。
2. 检查平台字幕清单。分别列出人工字幕、自动字幕及 `tlang` 翻译字幕；`live_chat` 不是字幕。缺少匹配原声的轨道只能说“没有匹配原声的字幕轨”，不能说“所有字幕都下载不了”。
3. 默认按目标语言选择非翻译字幕（人工优先于自动），再选择目标语言的平台自动翻译。有可用正文即保存，不为追求原声稿悄悄替换成付费转录；需要原声精度时使用 `--original-only` 并披露其他轨道。
4. 若返回 `needs_browser`，检查下节的网页文字稿。没有文字稿按钮、或侧栏不可用时，还必须检查播放器字幕菜单及实际 `timedtext` 请求。只拿到列表、按钮、HTTP 200 或空响应都不算成功。
5. 将取得的真实字幕通过 `import-captions` 导入，随后 `run` 可直接复用。平台字幕与 Modal 任务状态分开保存，不能为了复用字幕覆盖或伪造 `.job.json`。
6. 只有浏览器两条路径均无法取得满足要求的正文，才显式启用 `--allow-transcription`。已有 Modal 任务必须复用，不重交。
7. 分析前读取保存的全文。交付中明确区分平台原声字幕、配音字幕、自动翻译及 Whisper 识别稿，注明时间覆盖和未核实处。

## 浏览器执行契约：先读再动

首次使用浏览器前必须读取 `help://eval/browser`；下表仅用于默认字幕入口返回 `needs_observation` / `needs_player_check` 后继续核验，或默认模式的独立 CLI 退出 3 后手工接续。发生接口或参数错误时先核对文档，不连续猜另一套 API。

| 操作 | 当前 omp 写法 | 不可混用的写法 |
| --- | --- | --- |
| 打开并保存句柄 | `var tab = await browser.open({url, name})` | `browser.open(url)`；打开后直接使用未定义的 `tab` |
| 跨 Eval 单元复用 | `var tab = browser.tab(name)` | 为恢复变量反复 `open` 或重载页面 |
| 点击本次观察中的元素 | `await tab.id(element.id).click()` | `tab.click({role, name})`；硬编码旧 ID |
| 字符串选择器 | CSS、`aria/…`、`text/…`；具体语法以文档为准 | Playwright 的 `:has-text()` |
| 等待页面状态 | `waitForSelector` / `waitForText`，超时单位为毫秒 | `tab.waitForTimeout()`；固定 sleep 代替成功条件 |

仅默认模式的 CLI 退出 3、且没有可复用的自建标签页时才按下例打开一次（替换 `VIDEO_ID`）：

```javascript
var tab = await browser.open({
  name: 'youtube-captions',
  url: 'https://www.youtube.com/watch?v=VIDEO_ID'
});
console.log(await tab.observe());
```

浏览器已打开后，优先执行共享核验模块，而非让模型重写点击逻辑：

```javascript
var helperUrl = 'file:///Users/flyy/.omp/agent/skills/modal-whisper/browser-transcript.mjs';
var helperCode = await Bun.file(new URL(helperUrl)).text();
var {checkTranscript} = await import('data:text/javascript,' + encodeURIComponent(helperCode));
var check = await checkTranscript(tab, 'VIDEO_ID');
console.log(check.evidence); // 只显示状态、段数、首末时间；不打印整篇正文
if (check.captured) {
  var captured = check.captured;
  var expectedSegments = check.evidence.expected_segments;
  // 接下文内存 envelope → import-captions；不要从聊天显示重建数组。
}
```

- `captured`：正文已取得，但尚未保存、索引或证明全片覆盖；继续检查侧栏尾部及懒加载，再按下文导入。
- `access_blocked`：简介入口已检查，但没有取得正文，播放器被认证拦截；播放器字幕仍为 `unverified`，不是“两条路径失败”。
- `needs_observation`：点击失败、入口不唯一或页面状态不明；重新观察后处理真实错误，不能升级成无字幕。
- `needs_player_check`：正片尚未就绪、正在播广告，或存在字幕菜单但尚未取得正文；`player_check` 给出本次观察的菜单及问题。`available_needs_capture` 需继续选择实际轨道并解析目标 timedtext 正文，零请求不是无字幕。
- `platform_captions_unavailable`：仅在正片 ID 匹配、媒体已就绪、设置菜单实际展开且无字幕项、CC 明确不可用时返回；只代表当前会话未提供字幕。转录仍需下载可访问；匿名认证失败仅允许另有明确授权的 Safari Cookie 新路径核验，429 不重试。
- `task_complete: false`：浏览器核验回执不是字幕保存、索引或解读完成证明；播放器字幕检查未完成时不得自行升级结论。
- 模块不读 cookies、不自动登录、不提交 Whisper、不关闭标签页；原始正文留在 `check.captured`。已登录 Chrome relay 可用时可用自建标签页，不能导出凭证；relay 超时只能记不可用，不安装扩展或声称已核验。
- 页面全局元数据使用页面上下文 `tab.evaluate` 读取；本次实跑发现 `tab.run` 内 raw `page.evaluate` 可能读不到 `ytInitialPlayerResponse`。同会话更新文件后带 query 的 file import 也可能复用旧模块，上例从当前文件内容导入，避免旧代码继续运行。

- 观察结果必须用于决定下一步；点击简介展开后确认简介已展开，再根据新观察点击文字稿按钮。若简介已经展开，直接检查文字稿入口，不重复套用展开示例。
- 导航或重渲染会使 ID 失效。重新观察后在同一单元点击；不复制上次观察的数字 ID。按钮缺失或不唯一时检查页面状态、语言和范围，不扩大到任意含 `more` 的按钮。
- 不串联多个未经确认的点击，不用 `.catch(() => {})` 吞掉关键失败。点击失败或等待超时后，先 `observe()`，保留真实错误，再决定修正定位或切换路径。
- 等待文字稿必须以非空字幕段为成功条件。仅看到侧栏标题、字幕按钮或“不可用”提示，均不能判定已取得正文或所有路径失败。
- 播放器若正在播广告，不将广告的时长、字幕状态或网络请求当成目标视频证据；核对当前视频 ID 与媒体状态。
- 浏览器工具不可用时明确记录“浏览器未核验”，不能写成“两条路径已失败”或据此自动提交付费转录。退出码 3 不是重跑下载循环的理由。
- 播放器报 `LOGIN_REQUIRED` 时没有 `timedtext` 是访问阻塞证据，不是“无字幕”；先检查简介文字稿。若用户已明确授权 Cookie／下载，则可使用上方 Safari 原生分支，不必把开启网页脚本或实时录音当作前置条件。

## 浏览器路径一：显示文字稿

1. 完成上节的工具文档读取与句柄初始化。新建自己的标签页，不接管或导航用户已有标签页，不导出 cookies、不自动登录。
2. `observe()` 后点击简介的 `more / 展开`，重新观察，再点击 `Show transcript / 显示文字稿`。不能沿用别次元素 ID，也不要把 `More actions` 当成展开简介。
3. 等待真正的字幕段落，而非只等待侧栏标题。已实测的新版节点为 `transcript-segment-view-model`，旧版可能使用 `ytd-transcript-segment-renderer`。选择器超时先观察当前 DOM，不据此判定无字幕。
4. 从每段单独提取起始时间与正文，排除辅助朗读标签（如 `9 seconds`）、章节标题及推荐视频。新版页面的提取代码如下，`tab` 为已经打开文字稿的 BrowserTab：

```javascript
await tab.waitForSelector('transcript-segment-view-model', {timeout: 20000});
var captured = await tab.evaluate(() => ({
  videoId: new URL(location.href).searchParams.get('v'),
  title: document.title,
  segments: [...document.querySelectorAll('transcript-segment-view-model')]
    .map(node => ({
      time: node.querySelector('.ytwTranscriptSegmentViewModelTimestamp')?.textContent.trim(),
      text: node.querySelector('span[role="text"]')?.textContent.trim()
    }))
}));
```

提取完成后保留 `captured`，只打印段数、首尾时间；确认每段都有实际时间与非空正文，再在同一 JS Eval 内生成 envelope。先在完整对象上记录 `expectedSegments`。DOM 的时间转换和交接用下面代码，不手写 `segments: [...]`：

```javascript
var expectedSegments = captured.segments.length;
var transcriptData = {segments: captured.segments.map(segment => {
  if (!/^\d+:\d{2}(?::\d{2})?$/.test(segment.time) || !segment.text?.trim()) {
    throw new Error('抓取段缺少真实时间或正文；保留对象检查页面，不补造或静默丢弃');
  }
  return {
    start: segment.time.split(':').map(Number).reduce((total, part) => total * 60 + part, 0),
    text: segment.text
  };
})};
```

构造 envelope 时直接赋值 `data: transcriptData`、`expected_segments: expectedSegments`，其余来源字段按实际菜单/音轨填写，未知按下节契约保留 null；不能凭标题填原声。不打印整个数组、不重建文字、不提前关闭标签页；导入回执与原对象一致后才关闭。

5. 如有语言菜单，选择所需语言并确认其来源。人工/自动类型不明时保留未知，不能凭中文正文认定为人工或原声字幕。
6. 检查侧栏末尾。如有懒加载或虚拟化，应滚动收集并按时间和正文去重，不能把当前视口当全文。记录首末起始时间；总时长未知时不得编造覆盖率。
7. 将时间转换为秒，通过下节 `format: transcript` 导入。只提供起始时间的 DOM 文字稿仅导出 TXT，不以相邻段起始时间伪造结束时间。

## 浏览器路径二：播放器实际字幕请求

这条路径不依赖“显示文字稿”按钮。播放器或静态读取器声称字幕不可用，也不能替代实际响应验证。

1. 用 `observe()` 操作播放器 Settings → Subtitles/CC。确认当前 Audio track：英语配音的英语自动字幕不等于中文原声字幕。若需要平台中文翻译，通过 Auto-translate → Chinese (Simplified/Traditional) 选择，不能将译稿描述为原中文逐字稿。
2. 查看浏览器的实际网络请求。在 omp 中使用 `await tab.requests()`，寻找当前视频成功返回正文的 `/api/timedtext` 请求。核对 URL 的 `v`、`lang`、`tlang`、`kind`、`fmt`；不在日志中打印完整签名 URL、请求 headers 或 cookies。
3. 只使用播放器实际发出的完整请求 URL，不手工拼接语言、删除签名或改写过期链接。优先读取已有响应；若工具没有响应正文接口，可在同一页原样请求一次该 URL：

```javascript
const requests = await tab.requests();
const targetVideoId = await tab.evaluate(() => new URL(location.href).searchParams.get('v'));
const observed = requests.filter(r => {
  if (typeof r.url !== 'string') return false;
  const url = new URL(r.url);
  return url.pathname === '/api/timedtext' && url.searchParams.get('v') === targetVideoId
    && r.status === 200;
}).at(-1);
if (!observed) throw new Error('No successful caption request for the target video; check ads and player state.');
const response = await tab.run(async ({page}, url) => page.evaluate(async u => {
  const r = await fetch(u);
  return {status: r.status, body: await r.text()};
}, url), {args: [observed.url]});
```

4. 必须解析到非空的 `json3.events[].segs[].utf8` 和有效时间轴，才能算成功。`captionTracks.baseUrl` 与播放器实际请求可能不同：本次曾出现 baseUrl HTTP 200 但正文为零，而实际 `fmt=json3` 请求取得正文。不得将空 baseUrl 响应视为全部路径失败。
5. 原样保留平台提供的起止时间和滚动字幕重叠。不把空白换行事件当正文，不为凑三件套推算时间。下载受限则记录原因，HTTP 429 停止密集尝试，不绕过限制。
6. 将结果通过 `format: json3` 导入。导入之后看实际字幕表面或尾段核对来源及覆盖，关闭本流程新建的标签页。

JSON3 成功解析后直接保留原对象，例如 `var captionData = JSON.parse(response.body)`；在这个对象上记录 `var expectedSegments = captionData.events.filter(e => (e.segs || []).map(s => s.utf8 || '').join('').trim()).length`，构造 envelope 时用 `format: 'json3', data: captionData, expected_segments: expectedSegments`。不要转成 DOM 格式或从显示结果重新拼装。

## 浏览器导入与统一缓存

```bash
~/.omp/agent/skills/modal-whisper/transcribe import-captions 'YOUTUBE_URL' \
  --input - --output-dir "/Users/flyy/Documents/flyy/字幕存档"
```

`--input -` 从 stdin 接收下述 JSON envelope。助手应在内存中构造并通过 stdin 传入，不保存庞大的本地分段 JSON 或过期请求 URL；`--input PATH` 仅供已有捕获文件使用，不自动删除用户文件。

### 数据交接：不经过聊天显示结果

- `… N more items`、行截断和 artifact 提示仅表示工具输出显示不全，不表示内存对象缺失。检查原对象的段数和首末时间，禁止从显示出来的前 100 项手工重建 envelope，禁止据此断言 YouTube 懒加载。
- 已取得非空、来源匹配的对象就直接导入；不要为了构造 envelope 再次请求字幕。只打印段数、首末时间和状态等小型摘要，不打印完整字幕 JSON 或签名 URL。
- JSON3 使用原始 `format: json3` 导入，保留平台毫秒精度、结束时间与滚动重叠。禁止先按秒取整、按时间单键去重或转为仅含起始时间的 DOM 格式。
- 交接核对以实际待导入对象为准：JSON3 数所有拼接后非空的正文事件，不数窗口/空白事件；DOM 数已收集的真实段落。两者分段方式不同，不能互相要求段数相等。
- 创建或序列化 envelope 不是导入。必须启动 `import-captions` 并等待真实回执；中断恢复时先检查内存对象和已有回执，不凭打印结果宣告完成。

必需字段：

- `video_id`、`url`：从当前页面核对取得，二者及命令参数必须指向同一视频。
- `caption_language`：输出语言代码，如 `zh-Hans`；`source_language`：源字幕语言，如 `en`，类型不明的 DOM 原文可为 null。
- `translated`：明确的布尔值；`automatic`：明确的布尔值，DOM 类型未知时为 null。JSON3 必须提供源语言和人工/自动类型，翻译稿必须提供源语言。
- `format`：`json3` 或 `transcript`；`data`：分别为真实 JSON3 对象，或 `{"segments": [{"start": 秒数, "text": 正文}, ...]}`。DOM 模式禁止传入推算的 `end`。
- `expected_segments`：在原始抓取对象上计得的非空正文段数，正整数。必须在任何转换/交接前记录，不从手抄后的小数组重新计算。CLI 在任何字幕写入前检查缺失或数量不匹配并拒绝；这个数量只验证交接，不证明抓取已经覆盖全片。
- 可选 `duration`：可靠的媒体秒数；`audio_language`：实际观察到的音轨语言，未知可为 null。

例如，已在内存中构造真实 `envelope` 且保留抓取阶段的 `expectedSegments` 后，在同一 JavaScript Eval 中直接通过 stdin 导入；不再抓取、不手抄正文、不切到 Python：

```javascript
if (!Number.isInteger(expectedSegments) || expectedSegments <= 0) {
  throw new Error('缺少原始抓取段数；检查保留的 captured/JSON3 对象，不从显示结果重建');
}
envelope.expected_segments = expectedSegments;
console.log({videoId: envelope.video_id, format: envelope.format, expectedSegments});
var importProcess = Bun.spawn({
  cmd: ['/Users/flyy/.omp/agent/skills/modal-whisper/transcribe',
        'import-captions', envelope.url, '--output-dir', '/Users/flyy/Documents/flyy/字幕存档'],
  stdin: new Blob([JSON.stringify(envelope)]), stdout: 'pipe', stderr: 'pipe'
});
var importStreams = await Promise.all([
  new Response(importProcess.stdout).text(),
  new Response(importProcess.stderr).text(), importProcess.exited
]);
if (![0, 4].includes(importStreams[2])) {
  throw new Error(importStreams[1] || `导入退出码 ${importStreams[2]}`);
}
var importReceipt = JSON.parse(importStreams[0]);
console.log(importReceipt);
if (importReceipt.segments !== expectedSegments) {
  throw new Error('抓取与保存段数不一致；保留原对象排查，不能交付为完整字幕');
}
if (importStreams[2] === 4 || importReceipt.index?.status !== 'verified') {
  throw new Error('字幕已保存但索引未验证；复用保存文件修复索引，不重新下载');
}
```

若导入回执段数不匹配，保留原始对象排查，不能关闭页面再重新打开来“修复”。`expected_segments` 仍可能被误填，或原始抓取本来就缺段；CLI 的拒绝机制不代替覆盖核验。

导入会核对视频、语言来源、正文和时间轴；同一个锁保护命令行及浏览器导入。已存在的原声字幕不会被翻译稿覆盖，真实起止时间的字幕不会被只含起始时间的 DOM 文稿覆盖。缓存损坏或文件缺失时报错，不偷偷重转录。

平台产物统一为：

- `<ID>.platform.<语言>.txt`：带起始时间的全文。
- `<ID>.platform.<语言>.vtt` / `.srt`：仅在确有起止时间时生成。
- `<ID>.platform.source.json`：小型来源与文件清单，记录源/输出语言、是否翻译、人工/自动类型、取得方式、段数和覆盖限制。现有同结构平台来源记录也能复用。
- `run` 会优先复用匹配的有效平台缓存，即使同目录还有排队的 Modal 任务；不修改旧任务身份。

来源类型：`youtube_manual`、`youtube_auto`、`youtube_auto_translation`、`youtube_transcript_ui`。配音语言与源语言另行记录，不能把 `translated: false` 自动解释为“与视频原声相同”。

## 音频转录：用户直达与字幕兜底

用户明确指定直接音频转录时，在 Bash 中执行，不走 JS 字幕入口：

```bash
~/.omp/agent/skills/modal-whisper/transcribe run 'YOUTUBE_URL' --audio-only
```

- `--audio-only` 跳过平台字幕缓存及探测，也没有浏览器兜底；`--allow-transcription` 则保留字幕优先，仅在浏览器两条路径均无法取得满足要求的正文，或用户明确要求的原声精度平台稿无法满足时使用。二者不可一起传。原声未知不加 `--language`。
- 两种模式进入音频路径后都会继续已有的真实 `job_id`，不因排队重交。没有真实 job ID 的本地 `.job.json` 不能用于恢复。
- 若用户明确指定已有任务，也可用 `run ... --job-id JOB_ID` 直接恢复；它不会新建任务。显式 ID 与记录冲突时报错，不覆盖。
- Whisper 是原声识别，不是跨语言翻译。不能为满足不同语言的字幕目标而悄悄提交原声转录。
- 本机已配置依赖：yt-dlp、Node、ffmpeg/ffprobe、Modal 登录、`whisper-large-v3-transcription-api` 部署及脚本自己的 Python。不要改用系统 Python，不自动安装 SDK、本地模型或切换收费供应商。
- 单次下载到独立临时目录，验证解码、时间戳及转换前后时长，保存真实任务和调用 ID；任务提交前持久化身份。禁止并发写同一个 `.part`。
- 这是一条有限任务，不是常驻服务。不要添加服务名称、ready 日志条件或 `| head` 截断命令；外层不要用很短的 deadline 杀掉等待进程。脚本内部 `--timeout 3600` 是远程等待上限，不含下载/转换。
- 脚本负责按 15、30、60 秒、此后每 60 秒查询同一个任务。工具已后台运行时等待自动完成通知，不再启动 `sleep + status` 进程或反复查询文件。
- `queued` 只证明尚未开始。不得无证据声称 GPU 严重积压、已经等待若干小时或保证任务永不取消；时间只从真实 `created_at/started_at/completed_at` 计算。
- 超时退出码 **2** 只表示本次等待结束，脚本未取消远程任务；恢复同一任务。失败如实报告真实错误和任务 ID，不自动重新提交。

转录产物仍为 `<ID>.txt/.vtt/.srt`、小型 `<ID>.job.json` 及锁文件；`source_type: modal_whisper`。本地不导出分段 JSON，不保存完整元数据或过期播放链接。成功导出后 `run` 清理本流程临时音频及已完成任务的 Modal 输入音频，保留远程结果；排队、运行、失败、缺结果的任务不删输入，不删除用户本地原媒体或无关缓存。

手动查询/导出既有任务：

```bash
~/.omp/agent/skills/modal-whisper/transcribe status JOB_ID
~/.omp/agent/skills/modal-whisper/transcribe result JOB_ID \
  --format readable -o "/Users/flyy/Documents/flyy/字幕存档/VIDEO_ID"
~/.omp/agent/skills/modal-whisper/transcribe cleanup JOB_ID
```

独立 `result` 不自动清理输入；确认有效导出后才调用 `cleanup`。`submit LOCAL_MEDIA --language zh` 仍是明确上传本地媒体的入口，必须保存返回的真实 job_id/call_id。

## 验证与交付

- HTTP 200、文件扩展名、字幕轨列表或程序退出码均不能单独证明成功。必须实际解析到非空、时间顺序有效且不越界的正文。
- 时间覆盖不证明逐字准确；首段晚、尾部空缺或段间缺口不能直接称为静音。未知结束时间和未知媒体时长如实保留未知。
- 全片下载的验收分开核对：①抓取对象与导入回执的正文段数一致；②TXT 实际段数、首末时间与来源记录一致，JSON3 的 VTT/SRT 保留真实起止时间；③与已知视频总长比较，披露首尾差值和长缺口，不把“接近片尾”自动等同于逐字无遗漏；④索引摘要的末尾源文件行号覆盖最后一段，且限定该视频/文件的中段、尾段短语均能命中。
- `completed` 只表示本次保存完成；`index.status: verified` 只表示保存内容与索引、来源匹配且可检索，两者都不证明全片覆盖。未知总长或缺尾时标为“覆盖待核验/部分字幕”，不能报告全片完成。
- 缓存通过段数一致性检查仍可能只是一个已被正确保存的片段。用户要求全片时先查来源的总长与首末时间；已有完整原始对象则直接导入替换片段，不反复运行 `run` 来复用旧片段。
- 全文解读按回执的 `interpretation.read_paths` 分页读取；这些是物理文件行范围，不是字幕段号，多行字幕也必须读完。回执只是阅读计划，脚本不能证明模型理解了正文。
- 每页在工作上下文记四项：已读行范围、时间范围、主题、说话者（主播/观众留言/引用报道）。下一页接续，不用关键词抽样替代未读正文。工具仍截断时缩小该页范围补齐，不直接跳下一页。
- 生成全片总结前检查已读范围连续覆盖 `1..interpretation.total_lines`，并能给出各主要主题的时间定位。只读片段时只提供该片段解读，不宣称后半段没有讨论某主题或“标题引流”。
- 主播读出观众评论后反驳或保留意见时，要分别标注，不把评论原话并入主播立场。没有打开原始报道/法律文本独立核查时，只能写“主播引述/主播推断”；禁止写“多源印证”“已定罪”“法律要件已满足”。
- 明确区分“主播声称”“独立核实”及推断；译稿的机构名、金额等必须谨慎，不把英文配音再译回中文当作原始措辞。
- 交付包含文件链接、来源、时间覆盖与限制。没有正文时报告缺失条件，不让用户重复已经完成的操作。
- 解读时逐项区分原文陈述、个人经验、未完成研究和助手建议；不得把“可能”“实验一人”“结果未知”改写为已证实疗效，不补造剂量、时间窗、协议或证据等级。

回归验证：

```bash
/Users/flyy/.local/share/uv/tools/modal/bin/python \
  ~/.omp/agent/skills/modal-whisper/test_transcribe.py
```

实测记录（2026-11-10）：

- `qNQ47TENhIc`：实际播放器英语自动字幕 705 段，平台简中自动翻译 691 段，覆盖约 0.100–1126.633 秒，视频 1130 秒；已通过新 CLI 在 stdin 导入真实 JSON3、导出 TXT/VTT/SRT 并复用缓存。不能把它们称为中文原声字幕。
- `X6DPEKuC6HA`：网页文字稿 350 段，首末段起始 00:00 / 46:24；已通过新 CLI 导入真实 DOM 捕获并复用，仅输出 TXT，未伪造结束时间或媒体时长。
- 新目录中的实时 `--original-only` 请求在元数据受阻时返回退出码 3 / `needs_browser`，没有新建 Modal 任务。
- 既有真实 Whisper 任务 `1c2282babc3f4f6ea40a14bf5c19a3fc` 曾完成 TXT/VTT/SRT 导出；不代表今后的请求总能成功。

浏览器指引实测（2026-11-11）：

- `Tmw2dW0a9DY`：使用 `open({url, name})` 保存句柄，跨 Eval 单元用 `browser.tab(name)` 复用；每次重新观察后按元素 ID 点击简介展开和 `Show transcript`，条件等待取得 1118 段非空英文文字稿，首末段起始为 `0:00` / `2:20:10`。已截图核对文字稿界面并关闭验证标签页。此次仅验证浏览器路径，未验证保存、索引、全文解读或字幕来源类型，未提交 Modal 任务。
- `Tmw2dW0a9DY` 后续完整导入：原始 JSON3 为 8188 个事件、4094 个非空正文事件，经内存对象直接通过 stdin 导入；回执、来源和实际 TXT 均为 4094 段，另已导出 VTT/SRT。时间轴为 0–8416.680 秒，视频 8419 秒，片尾差 2.32 秒，未发现超过 15 秒的时间轴缺口；不据此断言片尾静音或识别逐字准确。索引 verified、scan_errors 为 0，每种文件格式均有 206 个索引块且覆盖最后源文件行；SRT 中段短语命中证据 14870、尾段短语命中证据 14973。本次未做全文解读，未提交 Modal 任务。


播放器判定回归：

```bash
node --test /Users/flyy/.omp/agent/skills/modal-whisper/test_browser_transcript.mjs
```

## 变更记录

- 2026-11-08：字幕优先 `run`、持久化任务身份、锁、退避恢复、时间轴及音频核对、可读格式导出；仅保存必要本地记录，成功后清理已完成任务输入。
- 2026-11-10：固化网页文字稿回退，区分播放器拦截与文字稿可读性。
- 2026-11-10：修复默认入口绕过浏览器直接转录的问题；默认只获取/复用平台字幕，失败以退出码 3 交给浏览器；新增 `--allow-transcription`、`--subtitle-language`、`--original-only` 及 `import-captions`，纳入实际 timedtext 请求、翻译来源、统一缓存、起始时间限定与任务隔离。
- 2026-11-11：命令层默认归档；新增限定文件的正文/来源/FTS 核验及结构化索引回执。索引失败返回退出码 4 与 `saved_not_indexed`，保留字幕以供恢复；固定唯一获取入口与解读证据边界。
- 2026-11-11：修正默认示例将中文解读误当中文原声的问题；新增 omp 浏览器接口速查、句柄复用和按本次观察点击的最小示例，明确接口错误先查文档、禁止吞掉关键异常及广告状态隔离；记录原视频文字稿路径实测。
- 2026-11-11：固化内存对象到 stdin 的无手抄交接，区分显示截断与数据缺失；导入示例增加正文段数和索引回执核对，禁止 JSON3 取整去重；全片验收分开检查实际文件、时间覆盖及中尾段索引，不将缓存一致或索引 verified 当作全片证明。
- 2026-11-12：前置跨模型执行入口、语言分离和退出码处理表；明确 429 停止、禁止以 VPS/安装依赖绕过；统一 agent-reach 字幕路由。修正 `subtitles` 中 `caps=asr` 轨道的自动字幕来源识别。
- 2026-11-12：针对跨模型实跑误用新增写入前 `expected_segments` 防护和成功回执的全文阅读计划；前置“保存不等于解读”验收，修正播放器请求示例为目标视频过滤，明确广告未核验、显示截断、说话者归属和外部事实核查边界。
- 2026-11-18：将会话内纠错落到共享技能与 CLI 回执：认证拦截和字幕不存在分离；前置简介 `more` 与 `More actions` 的区别；禁止索取登录 cookies／虚构参数；已知认证与限流阻塞禁止用 `--allow-transcription` 重试音频，保留浏览器导入和既有任务恢复。
- 2026-11-18：亲自实跑后增加 `browser-transcript.mjs`，CLI 回执直接给出模块和函数；把简介检查、正文提取与 blocked/unverified 区分变为可执行步骤，不再只依赖模型读规则。真实目标 `6DkF6WaHexU` 仍未取得正文，不能把流程修复或阳性对照成功当成该视频字幕成功。
- 2026-11-18 浏览器模块实测：`6DkF6WaHexU` 简介已展开、无文字稿入口、播放器 `LOGIN_REQUIRED`、目标 timedtext 请求 0，回执 `access_blocked`，正文未取得；Chrome relay 探测超时。阳性对照 `dQT-z0FBhzE` 在同样 `LOGIN_REQUIRED` 下由模块取得 316 段（00:00–42:03），通过内存对象导入，保存段数 316、索引 verified；这只验证对照，不证明目标视频字幕可取。
- 2026-11-18：修复 `xms3J-n2Vis` 会话中的过度结论：辅助模块自动核验已就绪、非广告、ID 匹配的播放器设置，记录菜单与 CC 状态；设置打开后若切广告或认证状态变化，撤销“未提供”判定。新增 `platform_captions_unavailable`（仅当前会话）及 `task_complete: false`，明确浏览器播放与下载访问独立、用户转录授权无需重复。播放器状态回归 12 项、现有默认字幕／阻塞后导入恢复回归 2 项通过。
- 2026-11-18 目标重跑：`xms3J-n2Vis` 下载器返回 `authentication_required`；浏览器简介已展开、无文字稿入口，播放器 `LOGIN_REQUIRED`，目标 timedtext 请求 0，回执 `access_blocked`、字幕清单 `unknown`、任务未完成。Chrome relay 服务存在但扩展未连接。已授权转录命令复用已知阻塞状态，未重新下载、未提交新 Modal 任务；没有字幕正文，保存／索引／全文阅读／中文解读均未完成。不能将流程优化或回归测试通过当作该视频转录成功。
- 2026-11-18：按用户明确授权，将 Safari Cookie 使用从全面禁止改为显式 `--cookies-from-browser safari`；默认仍匿名，Cookie 仅由 yt-dlp 原生在内存加载，不导出、不打印。贯通 `run`／`submit`／字幕元数据与音频下载，新增不提交 Modal 的 `download-audio`。新授权仅可重试匿名认证失败，同一认证失败／Cookie 权限拒绝／429 不循环。定向 Python 回归 21 项、浏览器状态回归 12 项通过；已有同名音频不覆盖。
- 2026-11-18 历史权限实测：一次 `download-audio xms3J-n2Vis --cookies-from-browser safari` 返回 Safari 库 `Operation not permitted`，当时未取得音频；OMP 宿主为 Terminal.app。这仅代表当次。后续 `run` 已取得元数据，另一次音频失败为 `The downloaded file is empty`，不能再沿用“缺少完全磁盘访问”的结论。
- 2026-11-18 本轮修复：音频下载捕获当前 stderr，并以 `download_failed`／`audio_download` 输出空媒体、认证、429、Cookie 加载失败或未分类错误；空文件不会生成 Whisper 任务。新元数据会清除旧诊断字段，下载失败保存独立 `download_failure`，有效音频通过检查前不连接 Modal。24 项定向回归通过；实际目标结果另按本轮回执记录。
- 2026-11-18 本轮目标成功实跑：`xms3J-n2Vis` 元数据6303秒、匿名网页仍 `LOGIN_REQUIRED` 且简介无文字稿入口；Safari 原生音频下载成功，经检查后创建真实任务 `6f943a34fa17410ab329730e774735b4` 并完成。Whisper large-v3 自动识别中文，保存 TXT/VTT/SRT 共2829段，时间轴2.860–6301.140秒，解码媒体6305.152秒，末尾差4.012秒、无大于15秒的时间轴缺口；不据此保证逐字准确。索引各格式153块、TXT覆盖到2829行，中段及尾段检索证据24208／24281命中同源SRT；远程输入音频已清理，结果保留。修复索引未使用 `detected_language` 导致语言为空的问题，增加1项集成回归通过，重新索引后证据语言为 `zh`。按1–203／204–1400／1401–2829分段连续阅读全文后完成中文解读；未做外部事实核查。
- 2026-11-18：按用户“授权a，以后保持常态”的明确要求，允许限定于其主动发起的 YouTube 字幕／中文解读任务的持续 Safari 登录态授权；首次 run 可带 Safari 参数，仍优先平台字幕、不自动转录、不导出凭据、不改全局配置，保留撤回和失败停止边界。
- 2026-11-23：omp 统一入口串联 CLI 和浏览器核验，且不自动提交 Whisper；增加已打开的新版文字稿节点提取回归。
- 2026-11-25：统一入口增加显式 `audioOnly`／`--audio-only`；跳过平台字幕及浏览器，保留已存在的 Whisper 任务与权限边界。将 JavaScript challenge 错误单独分类；音频下载失败立即交付当前回执，不切换浏览器、不重试。
- 2026-11-25：显式音频改为直接 Bash CLI，避免长驻 Eval 复用旧入口时忽略 `audioOnly`；JS 字幕入口拒绝该旧参数。默认浏览器核验只复用原页，在播放器就绪后至多续查一次；字幕未核验则如实停止。
