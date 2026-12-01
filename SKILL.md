---
name: modal-whisper
description: YouTube 字幕、文字稿、音频下载、视频解读必用。只下载音频执行 transcribe download-audio URL；直接音频转录执行 transcribe run URL --audio-only；要“有字幕取字幕、无字幕或 429 自动转 Whisper”时执行 transcribe run URL --auto-fallback，失败即停，不进浏览器。这些 Bash 路径默认匿名（android,web 客户端），仅在回执要求认证时追加一次 --cookies-from-browser safari。普通字幕请求走 acquire-captions.mjs（默认匿名优先，仅退出 3 核验浏览器）。
---

# 视频字幕获取、音频下载与无字幕转录

## 先执行：跨模型最短路径

先按用户原话选唯一路径，不要让模型先用 `yt-dlp` / `curl` 预探测或连发多次请求：

| 用户要求 | 唯一执行动作（单次请求，禁止并发或预探测） |
| --- | --- |
| **“SubDown 模式 / 有字幕取字幕，没字幕或 429 自动转 Whisper”** | 直接在 **Bash** 执行（`timeout: 0`）：<br>`/Users/flyy/.omp/agent/skills/modal-whisper/transcribe run 'YOUTUBE_URL' --auto-fallback`<br>先取平台字幕；无字幕或字幕 `HTTP 429` 时，自动下载音频并提交 Modal Whisper。 |
| **“只下载音频 / 下载这个视频的音频”** | 直接在 **Bash** 执行：<br>`/Users/flyy/.omp/agent/skills/modal-whisper/transcribe download-audio 'YOUTUBE_URL'`<br>只下载并校验完整音轨，不查字幕，不提交 Whisper，不开浏览器。匿名走 `android,web` 客户端，认证被拦时再加一次 Safari Cookie。 |
| **“直接走音频转录 / 用 Whisper 转录”** | 直接在 **Bash** 执行（`timeout: 0`）：<br>`/Users/flyy/.omp/agent/skills/modal-whisper/transcribe run 'YOUTUBE_URL' --audio-only`<br>跳过 JS Eval、平台字幕及浏览器；复用同视频已有 Whisper 任务或成品。 |
| **“获取字幕 / 中文解读”**（未指定用音轨重做） | 在 JS Eval 执行 `acquireCaptions(browser, 'YOUTUBE_URL')`（**默认不传 `cookiesFromBrowser`**，优先匿名获取平台字幕，避免账号/Cookie 风控波及普通字幕）。<br>仅退出码 `3` 才开浏览器核验，不自动提交 Whisper。若本机浏览器核验被 `google.com/sorry` 机器人页拦截或匿名 429，直接改走 Bash `run 'YOUTUBE_URL' --auto-fallback --cookies-from-browser safari`（已获 Safari 登录态授权时）。 |

回答语言、字幕目标语言、原声音轨语言是三个独立概念。**不要把中文解读自动转换为 `--language zh` 或 `--subtitle-language zh-CN`**。

### 为什么不混用 Cookie 与字幕路径、以及防 429 机制

1. **普通字幕路径保持匿名优先**：带 `--cookies-from-browser safari` 提取字幕时，账号级风控或无完全磁盘访问权限会导致连有字幕的视频也被限制；因此普通字幕请求默认匿名执行，遇到认证拦截时由 `acquire-captions.mjs` 转交浏览器文字稿提取（浏览器文字稿在 `LOGIN_REQUIRED` 下也能获取正文）。
2. **Bash 音频与转录路径同样先匿名**：`download-audio`、`--audio-only`、`--auto-fallback` 默认使用 `--extractor-args "youtube:player_client=android,web"`，避开 Web 客户端的 SABR 流式限制与 `n-challenge` 失败；只有回执明确 `authentication_required` 时才追加一次 `--cookies-from-browser safari`（此时内部切回 Web 客户端以支持 Cookie），不反复重试。
3. **字幕 429 与音轨下载 429 已解耦**：`/api/timedtext` 字幕接口的 429 限流不会再锁死后续音频下载；`rate_limited` 通过回执里的 `blocked_at` 计时，5 分钟（300 秒）冷却后自动失效，旧的 `.job.json` 不会永久卡死。
4. **字幕请求自带 yt-dlp 原生兜底**：签名 `timedtext` URL 被 429 或拒绝时，先用 `yt-dlp --write-subs --write-auto-subs --sub-format json3` 原生下载器拉取一次（复用其 Cookie Jar 与 TLS 指纹）；仍失败才返回字幕错误，由 `--auto-fallback` 决定是否降级 Whisper。
5. **轻量音轨选择与克制重试**：音频下载优先选择 `bestaudio[ext=m4a][abr<=128]` 低码率音轨，减少分片数与触发风控的概率，同时保持单次重试上限。

`--auto-fallback` 只对“无字幕 / 字幕 429”降级；`authentication_required` 仍返回退出码 `3`，需加一次 Safari Cookie 重试，不会因为匿名失败就自动提交付费转录。

**参数互斥**：`--audio-only`、`--allow-transcription`、`--auto-fallback` 三者在 CLI 里是互斥组，同传会直接报 `not allowed with argument` 退出。按意图只选一个；显式音频用 `--audio-only`，字幕优先兜底用 `--auto-fallback`，已在浏览器两条路径核验后再转录用 `--allow-transcription`。

**登录态可即时解锁匿名 429**：匿名路径撞 `HTTP 429` 后，5 分钟冷却只是默认缓解；若用户**新登录** YouTube（Safari 存有有效会话），同一 URL 追加 `--cookies-from-browser safari` 属"新授权上下文"，可立即通过而不必等冷却。判定依据是回执 `cookies_from_browser: "safari"` 且不再出现 429——本例实测：登录前匿名 429、登录后同 URL 带 Cookie 即 `downloaded_verified`。同一登录态再次失败、Cookie 库权限拒绝（`Operation not permitted`）或仍 429 才停止。

---

## 路径 A：SubDown 备援、显式音频下载或 Whisper 音频转录（Bash 直达）

此路径直接在 Bash 执行，不先读浏览器文档，也不调用 JS 字幕入口；长任务 Bash 传 `timeout: 0`。从 stdout 读本次 JSON 回执：

```bash
# 1. SubDown 智能备援：优先平台字幕；无字幕或字幕 429 时自动下载音频并提交 Modal Whisper
/Users/flyy/.omp/agent/skills/modal-whisper/transcribe run 'YOUTUBE_URL' --auto-fallback

# 2. 仅下载音频（默认 ~/Downloads/YouTube音频，可用 --output-dir 指定）：
/Users/flyy/.omp/agent/skills/modal-whisper/transcribe download-audio 'YOUTUBE_URL'

# 3. 跳过字幕，强制音频 + Modal Whisper：
/Users/flyy/.omp/agent/skills/modal-whisper/transcribe run 'YOUTUBE_URL' --audio-only
```

上面三条默认不带 Cookie。仅当回执 `error_category` 为 `authentication_required` 时，原命令追加一次 `--cookies-from-browser safari` 重试；其余错误不换参数密集重试。

不要把 `audioOnly` 传给 `acquireCaptions`。显式音频若收到 `download_failed`（退出码 `1`），立即读取回执中的 `stage`、`error_category`、`detail` 用用户语言如实报告并结束本轮，不切回浏览器。

---

## 路径 B：普通字幕请求（JS 入口 + 退出 3 浏览器核验）

下列 JS 步骤只用于普通字幕请求：

1. 在 omp 读 `help://eval/browser` 后运行下方 JS 字幕入口。内部执行 `transcribe run`；只在退出 `3` 时创建自有标签页并调用 `checkTranscript`。不另用临时 Python、`yt-dlp`、`curl`、Modal SDK 或 VPS。
2. 原声未知时不加语言参数；明确确认原声后才加 `--language`。只有用户要求某种语言的字幕文件时才设置 `--subtitle-language`。若标题/频道为中文而回执只给到 `en` 自动轨，视为机器翻译：先尝试一次原声轨（`--subtitle-language zh` 或对应原声代码）；仍只有英文轨时，解读开头必须标注“基于机器翻译，专名可能失真”，关键专名需回到原声核验。字幕为英语也可直接阅读并中文解读。
3. `exitCode` 是 CLI 的退出码；`browserCheck.evidence` 才是浏览器核验结果。`browserError` 表示浏览器打开或检查失败，不是无字幕。拿到 `browserCheck.captured` 后保留同一 Eval 对象，检查尾部/懒加载及来源，再用原对象和捕获时的 `expected_segments` 导入，不从显示结果抄写。
4. 成功回执的 `interpretation.status: not_started` 表示尚未解读。先执行下文适用的上下文检查点，再依次读取 `interpretation.read_paths` 的所有页，逐页记时间段、议题和说话者，读至末行才生成全片解读。
5. 最终分别交代“字幕保存/索引/全文阅读/外部事实核查”。缺一个就如实写未完成；不拿 `completed` 或 `verified` 代替其他阶段完成。

```javascript
var {acquireCaptions} = await import('file:///Users/flyy/.omp/agent/skills/modal-whisper/acquire-captions.mjs');
var acquisition = await acquireCaptions(browser, 'YOUTUBE_URL', {
  // 默认匿名优先；仅在明确需要登录态时才传 cookiesFromBrowser: 'safari'
});
console.log({
  exitCode: acquisition.exitCode, receipt: acquisition.receipt, detail: acquisition.detail,
  browser: acquisition.browserCheck?.evidence, browserError: acquisition.browserError,
});
```

默认字幕路径需要继续核验时直接复用 `acquisition.tab`；如已有自建目标标签页，可传 `{tab}`，入口不会导航该页。仅在需求或授权成立时传 `language`、`subtitleLanguage`、`originalOnly`、`cookiesFromBrowser: 'safari'` 或 `outputDir`。入口不自动导入网页文字稿。

### OMP 字幕专用模式：保存 → 切换上下文 → 解读

这一步只用于用户要求解读、字幕已保存且当前会话提供 `context_notes` 和 `new_context` 的情况。平台字幕、缓存、浏览器导入和音频转录都使用同一检查点；只取字幕文件时直接交付。

**硬门禁**：`interpretation.status: not_started` 时不得直接输出解读。先按本节流程更新 `context_notes` 并调用 `new_context({})`（会话不提供时跳过），然后必须用 `read` 读取 `interpretation.read_paths` 的全部页；未读完全部页不得输出时间线、议题或结论。输出解读时必须写明实际读取的行号范围；未读不得声称“已按计划阅读”。

1. 取得含 `interpretation.file`、`total_lines` 和 `read_paths` 的保存回执后，不读字幕正文。先读现有 `context_notes`，保留其他任务笔记，更新这次字幕任务的一小节。记下用户的解读要求、视频标识、来源及时间覆盖、本地文件的绝对路径、总行数和下一步从第 1 行开始读。
2. 单独调用 `new_context({})`，不要在同一批工具调用中读取字幕。下一轮根据笔记用 `interpretation.read_paths` 读原文件（每 200 行或更小范围），无需重跑获取、索引或转录。
3. 特别长的字幕按页续读；定期把已读连续行号、下一页起始行、主要主题及时间点和说话者写入同一小节，最终核对连续覆盖至末行再做全片解读。

---

## 本次错误是唯一归因依据

- `run` 的元数据、浏览器播放、音频下载是三个独立访问面。元数据成功不证明音频能下载；匿名浏览器 `LOGIN_REQUIRED` 也不能否定 Safari 原生下载路径。
- 字幕优先路径已完成浏览器核验、已获转录授权且下载访问未受阻时，才执行一次 `run URL --allow-transcription`（默认匿名；仅认证拦截时加 `--cookies-from-browser safari`）。
- 音频下载失败返回退出码 **1**、`status: download_failed`、`stage: audio_download`、`error_category`、当前 `detail` 和 `transcription_submitted: false`。先读这些字段，不根据命令含 `--cookies-from-browser` 推断 Cookie 读取失败。
- **显式音频路径收到 `download_failed`：立即用用户语言报告失败阶段、当前报错、未提交 Whisper；结束本轮。** `reused: true` 表示复用了冷却期内的访问阻塞，本轮未发起新下载。

| 当前证据 | 允许诊断 |
| --- | --- |
| `error_category: empty_media` | 未取得有效音频，具体原因未知；不建议完全磁盘访问，不提交 Whisper |
| `authentication_required` | 当前下载认证失败；字幕是否存在仍未知 |
| `rate_limited` | 429 限流，停止当前下载路径（冷却期 5 分钟（300 秒）内不重复撞击） |
| `cookies_unavailable` | Cookie 加载失败；只有同时存在 Safari 库明确的文件权限拒绝（`Operation not permitted`），才解释对应 macOS 完全磁盘访问权限 |
| `javascript_challenge_failed` | 下载器报告 YouTube JavaScript challenge 解算失败；不是 Safari 文件权限或 Whisper 排队。不自动升级依赖或再次下载 |
| `media_download_failed` | 保留当前错误，原因未归类；禁止补成认证、权限、地域或依赖问题 |

| 退出码 / 回执 | 下一步 | 禁止 |
| --- | --- | --- |
| 0 / `completed` | 核对文件、来源、覆盖和 `index.status`，读完 `interpretation.read_paths` 后解读 | 把获取完成当成解读完成；只读首个显示窗口就总结全片 |
| 3 / `needs_browser` | 默认字幕路径：检查网页文字稿、播放器实际字幕响应，取得正文后 `import-captions`；`--auto-fallback` 遇 `authentication_required` 也返回 3，追加一次 Safari Cookie 重试 | 接续显式音频请求、重跑 `run`、换格式/客户端/UA/IP/VPS 密集试探、宣称视频无字幕 |
| 4 / `saved_not_indexed` | 保留现有文件，按回执修复索引，再复用同一目录 | 重新下载或提交转录 |
| 2 / 转录等待超时 | 保留真实 job ID，恢复同一任务 | 重交任务或声称已取消 |
| 1 / `download_failed` 或其他错误 | 读取本次 `stage`、`error_category`、`detail`；显式音频路径立即报告并停止 | 切回浏览器、重复下载、用旧错误解释新失败 |

---

## 认证拦截与浏览器核验契约

**`LOGIN_REQUIRED` / `Sign in to confirm you're not a bot` 仅证明当前播放或下载被拦截，不证明没有字幕。**

**浏览器不可用分支**：先确认 `browser.open` 可用。若打开超时、本机没有 Chromium/Chrome/Edge（`pgrep` 无进程且无 Playwright 缓存），**或打开后被重定向到 `google.com/sorry`（"unusual traffic" 机器人验证页）**，都停止重试浏览器，也不得把 `browserError` 记为“无字幕”。该机器人页是 headless WebKit 的独立 IP/profile 被 YouTube 风控，与你本机 Safari 是否登录无关，反复重开标签页不会通过。此时若匿名回执为 `authentication_required` 或 `rate_limited`，向用户说明需要读取本机 Safari Cookie，并请求一次明确授权；获准后只执行一次 `run URL --auto-fallback --cookies-from-browser safari`，成功即保存/导入并解读，失败按回执报告。未获授权则报告“浏览器不可用且未授权 Cookie”，不得继续试探。

1. `needs_browser` 后在已打开的自建标签页调用 `browser-transcript.mjs` 的 `checkTranscript(tab, videoId)`。它负责简介 `more / 展开 → 重新观察 → Show transcript`；未取得正文时，仅对已就绪、ID 匹配、非广告的正片自动打开播放器 Settings 并记录菜单。
2. 播放器报登录错误时也必须检查简介文字稿。展开后无文字稿按钮，记“简介未显示文字稿入口”；播放器被拦截且没有 `timedtext` 请求时，记“播放器字幕未核验”，不得记“无字幕”。

| 实际观察 | 允许结论／下一步 |
| --- | --- |
| 播放器认证失败，文字稿非空 | 立即从内存对象导入字幕、验证索引、全文阅读；不下载音频 |
| 播放器认证失败，简介无入口或文字稿也被拦截 | `access_blocked`；字幕是否存在未知；若尚未用 Safari Cookie 核验，可走一次 `--cookies-from-browser safari` |
| 正片可正常播放，文字稿与实际播放器字幕路径均无法取得正文 | 可在获授权后执行 `run URL --allow-transcription --cookies-from-browser safari`；用户只要求音频时使用 `download-audio` |

### 浏览器路径一：显示文字稿（DOM 提取与导入）

```javascript
var helperUrl = 'file:///Users/flyy/.omp/agent/skills/modal-whisper/browser-transcript.mjs';
var helperCode = await Bun.file(new URL(helperUrl)).text();
var {checkTranscript} = await import('data:text/javascript,' + encodeURIComponent(helperCode));
var check = await checkTranscript(tab, 'VIDEO_ID');
console.log(check.evidence);
if (check.captured) {
  var captured = check.captured;
  var expectedSegments = check.evidence.expected_segments;
  var transcriptData = {segments: captured.segments.map(segment => {
    if (!/^\d+:\d{2}(?::\d{2})?$/.test(segment.time) || !segment.text?.trim()) {
      throw new Error('抓取段缺少真实时间或正文');
    }
    return {
      start: segment.time.split(':').map(Number).reduce((total, part) => total * 60 + part, 0),
      text: segment.text
    };
  })};
}
```

### 浏览器路径二：播放器实际 `/api/timedtext` 请求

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

JSON3 成功解析后直接保留原对象 `var captionData = JSON.parse(response.body)`，记录 `var expectedSegments = captionData.events.filter(e => (e.segs || []).map(s => s.utf8 || '').join('').trim()).length`，构造 envelope 时用 `format: 'json3', data: captionData, expected_segments: expectedSegments`。

### 浏览器内存对象直接通过 stdin 导入

```javascript
if (!Number.isInteger(expectedSegments) || expectedSegments <= 0) {
  throw new Error('缺少原始抓取段数；检查保留的 captured/JSON3 对象，不从显示结果重建');
}
envelope.expected_segments = expectedSegments;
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
```

---

## 字幕保存目录、任务管理与回归验证

- 默认字幕归档目录：`/Users/flyy/Documents/flyy/字幕存档`；独立复核命令：`'/Users/flyy/Documents/flyy/字幕知识库/kb' verify 'VIDEO_ID.platform.en.txt'`。
- 默认音频下载目录：`~/Downloads/YouTube音频`（可通过 `--output-dir` 指定）。
- 手动查询/导出/清理既有 Modal 任务：
  ```bash
  ~/.omp/agent/skills/modal-whisper/transcribe status JOB_ID
  ~/.omp/agent/skills/modal-whisper/transcribe result JOB_ID --format readable -o "/Users/flyy/Documents/flyy/字幕存档/VIDEO_ID"
  ~/.omp/agent/skills/modal-whisper/transcribe cleanup JOB_ID
  ```
- 回归测试验证命令：
  ```bash
  /Users/flyy/.local/share/uv/tools/modal/bin/python ~/.omp/agent/skills/modal-whisper/test_transcribe.py
  node --test ~/.omp/agent/skills/modal-whisper/test_browser_transcript.mjs
  ```
