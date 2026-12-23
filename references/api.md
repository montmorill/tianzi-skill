# hongboticu / 薨站 API、回环 API 与 QQ 命令

源码参考：`hongboticu/hongbotsite/{tianzi,lexicon,ratelimit,app,config}.py`、`hongboticu/tianzi_inter.py`、`Tianzi/apiserver.py`、`Tianzi/ahainit.py`。站点源码仓库：<https://forgejo.hongbot.icu/WFLing/hongboticu>。设计文档：`hongboticu/LLM.md`。

## 1. 域名一览

| 域名 | 用途 |
|---|---|
| `tianzi.hongbot.icu` | 填字网页、填字 API、词库浏览/编辑 API、灵感 API、用户系统 |
| `api.hongbot.icu` | 旧 JSON API：`POST /tianzi` 仅 307 跳到 `https://tianzi.hongbot.icu/api/tianzi`；还有 `/status`、`/status_history`、`/natter` 等 |
| `l.hongbot.icu` | 短链跳转（如 `l.hongbot.icu/tzh2` 填字手册、`/how2rept` 重复语法说明、`/tzrh` 填字仓库） |
| `hongbot.icu` | 主站导航页 |
| `status.hongbot.icu` | 状态页 |
| `proxy.hongbot.icu/{端口}/...` | 回环端口代理（原样转发到 `127.0.0.1:{端口}`） |
| `go.hongbot.icu` / `misc.hongbot.icu` / `motalang.hongbot.icu` | 路径转发 / 杂项 / motalang 工具 |

## 2. 填字解释器 API（公开）

### 线上：`POST https://tianzi.hongbot.icu/api/tianzi`

请求（JSON）：

```json
{"cmd": "今天[[早 午 晚]]饭吃[[报菜名]]", "stack": false}
```

- `cmd`：要运行的填字模板（≤ 65535 字符；输出开头空白会被裁剪，不可见控制字符转义为 `U+XXXX`）。
- `stack`：可选，默认否；为 `true` 时响应额外带 `callstack`（调用栈，如 `Choice(568.1μs); Lex(693.6μs); `）和 `ast`（机读语法树 dict）。语法树很大，排错时才开。

响应（通常 HTTP 200）：

```json
{"status": "ok", "errno": 0, "msg": "今天晚饭吃卤斑鸠"}
```

- **模板自身的错误不会变成非 200**：词库不存在等错误以 `(E43.1)` 形式写在 `msg` 里，`errno` 仍是 0。检查 `msg` 中是否含 `E数字` 即可。
- 带 `stack:true` 时多出 `callstack`、`ast`（结构：`input/output/final/error/duration_us/ast`，供网页「语法树」面板渲染）。
- 网页 API **不返回 H 开头的提示**和 `censor` 状态；也不支持 QQ 的内置字段（`qq`/`QQAPI`/`sys` 不存在于网页调用）。
- 输出里的屏蔽词会在服务端被替换（`status.censor` 默认开启）；`msg` 已和谐。

限流（`hongbotsite/ratelimit.py`，适用于该接口）：

- 每 IP 令牌桶：速率 1.5 token/s，桶容量 16；令牌不足时排队等待（每 IP 最大排队 8）。
- 超过排队上限返回 HTTP 429：`{"status":"err","errno":65533,"msg":"请求过多。请停止发送更多请求，否则封IP后果自负！"}`；**连续 10 次 429 封 IP 1 小时（HTTP 403 无内容）**。
- 多个 IP 同时被限流会触发全局散热：HTTP 503 `{"status":"err","errno":65532,"msg":"服务器散热中，请五分钟再试"}`。
- 因此脚本批量抽样时要限速（约每次间隔 ≥ 0.7s），不要并发狂刷；遇到 429/503 立即停下等待。`scripts/tianzi.py` 默认逐个请求并做基本退避。

### 旧地址：`POST https://api.hongbot.icu/tianzi`

请求体同上，返回 307 重定向到 `https://tianzi.hongbot.icu/api/tianzi`（保方法、保请求体）。新代码直接用同源地址。

### 网页参数

- <https://tianzi.hongbot.icu/>：填字页；`?demotext=<URL 编码的模板>` 可预填并运行；页面内 `Ctrl+F` 或「格式化」按钮可折叠嵌套域。
- <https://tianzi.hongbot.icu/howto>：填字手册；`/lex`：词库面板片段；`/ast`：语法树面板片段。
- 「来点灵感」面板：浏览/发布社区模板（见 §4 灵感 API）。

### 本机回环 API（仅服务端/本机 Aha 进程，默认 `127.0.0.1:47104`）

`Tianzi/apiserver.py`（`Tianzi` 包被导入时会自动 `start_api()`，线程 daemon 运行）：

| 方法与路径 | 请求 | 响应 |
|---|---|---|
| `POST /tianzi` | `{"cmd": "...", "ast": false}` | `{"ret", "errno", "msg", "status": {"censor": bool, "hints": [...]}, "cs": 调用栈, "ast": dict\|null}` |
| `POST /tianzi/censor` | `{"text": "..."}` | `{"text": "和谐后的文本"}` |
| `GET /lexicons/{词库名}` | — | `.pq` 二进制文件（>32MiB 返回 413） |
| `GET /lexsource/{词库名}` | — | 源 TSV/CSV（sha256 校验不一致 409） |
| `GET /lexmeta/{词库名}` | — | 纯文本元数据 |
| `GET /lexlist/` | — | 换行分隔的词库名纯文本 |

- `ret` 未和谐；`status.censor` 为真时需再调 `/tianzi/censor`。`hints` 是 H31/H42/H44 警告文本列表。
- hongboticu 的 `/api/lex/jsonmeta/{name}` 会转发上游 `/lexjsonmeta/{name}`（线上部署版本提供）；本仓库克隆里的 `apiserver.py` 可能较旧没有该路由，以线上为准。
- `tianzi_inter.py` 可用环境变量 `TIANZI_API_BASE`、`TIANZI_API_TIMEOUT` 指向别处。

## 3. 词库 API（都在 `tianzi.hongbot.icu`）

### 公开（不需要登录/人机验证）

| 接口 | 返回 |
|---|---|
| `GET /api/lex/list` | `{"names": [...], "alias": {"name": "别名表", "filename": "reserved/alias.tsv", "columns": 2, "has_header": false}, "site_key": "...", "max_view_bytes": 8388608, "repo_url": "https://forgejo.hongbot.icu/WFLing/TianziLexs"}` |
| `GET /api/lex/jsonmeta/{lexname}` | 词库元数据 JSON（字段解读见 `references/lexicons.md`）；404 `{"detail": "没有这个词库：X"}` |

`lexname` 必须 URL 编码（`urllib.parse.quote(name, safe="")`），词库名可含 emoji/汉字/全角符号。列表层与 `jsonmeta` 带 ETag/304 缓存。

### 需要登录（+ 会话首次还要过 Turnstile）

| 接口 | 返回 |
|---|---|
| `GET /api/lex/meta/{lexname}` | 纯文本元数据（`Lexicon.fmt_metadata()` 的排版文本） |
| `GET /api/lex/content/{lexname}` | `.pq` 词库二进制（本站上限 8 MiB） |
| `GET /api/lex/source/{lexname}` | 源文件文本（TSV/CSV）；`别名表` 走保留名 `alias` → `reserved/alias.tsv`，响应头 `x-lex-source-filename` 给源文件名 |

未登录返回 401。登录态是网站用户系统会话 cookie（QQ 绑定注册/登录：`/user/api/*`，见 `LLM.md`）。脚本不要尝试绕过登录/人机验证。

### 编辑接口（登录 + Turnstile + Forgejo 授权；只开 PR，不直接改线上）

| 接口 | 说明 |
|---|---|
| `GET /api/lex/source/{lexname}/edit` | 取编辑基准（`base` 三档：本地源文件 / 该用户已开 PR 分支 / 仓库默认分支），校验是否可改、是否需要先授权 Forgejo |
| `POST /api/lex/source/{lexname}` | 提交整份新内容：`{"content": "...", "base_sha256": "...", "dont_merge_instantly": false}`；有未关闭 PR 则追加 commit，否则新建 PR |
| `POST /api/lex/source/{lexname}/delete` | 删除源文件并开 PR：`{"base_sha256": "..."}`（可空） |
| `POST /api/lex/create` | 新建空词库并开 PR：`{"name": "...", "content": ""}` |
| `GET /api/lex/auth/forgejo/start` → `…/callback`、`GET /api/lex/auth/forgejo/status` | 按人 OAuth2 授权 Forgejo（开 PR 用） |

- 提交时 `Dont-merge-instantly: <非空值>` trailer 可阻止自动合并服务立即合并。
- 合并后由外部编译流程重编 `.pq`；编译失败/空文件/表头错的文件不会出现在 `/api/lex/list`。
- 以上接口面向网页前端，仅供了解/排查；**写填字时无需调用编辑接口**，查词库用公开的 `list` + `jsonmeta` 即可。

## 4. 灵感 API（模板示例，`tianzi.hongbot.icu`）

网页填字页的「来点灵感」。灵感记录字段：`id / qq / created / updated / title / instruction / result / parent_id / likes / dislikes / used / my_vote`（`parent_id` 非空的是「仅结果」灵感，挂在父灵感下；`instruction` 是模板，`result` 是某次运行结果）。

公开读接口：

| 接口 | 说明 |
|---|---|
| `GET /api/inspirations/ids?offset=0&limit=32` | 可见灵感 ID 列表（按 `赞−踩−√t+50/(50u+1)` 排序），`{"ids": [...], "has_more": bool, "deleted": [...]}`；`limit` 1–100 |
| `GET /api/inspirations/items?ids=2,7` | 按 ID 批量取详情：`{"items": [...]}`（已删除/低于阈值的返回空） |
| `GET /api/inspirations/results?parent=ID&offset=0&limit=16` | 某灵感下的「仅结果」条目 |
| `GET /api/inspirations/random` | 随机返回一个 `赞−踩 > 0` 的普通灵感：`{"id": 62}`；没有则 404 |
| `GET /api/inspirations/nicks?qqs=...` | 批量昵称；未登录返回占位「▒▒▒▒」 |

需要登录（POST JSON）：

| 接口 | 请求体 / 说明 |
|---|---|
| `POST /api/inspirations/publish` | `{"title"?, "instruction", "result"?, "mode"?: "cmd"|"both"|"result", "parent_id"?, "alias"?: false}`；`alias:true` 同时向别名表开 PR（需标题、需 Forgejo 授权）。当前服务端防篡改 hash 校验默认关闭 |
| `POST /api/inspirations/use` | `{"id"}`：「去试试」计数 +1 |
| `POST /api/inspirations/vote` | `{"id", "vote": 1|-1|0}`：赞/踩互斥（冲突 409） |
| `POST /api/inspirations/delete` | `{"id"}`：仅作者本人删除 |

`scripts/tianzi.py insp random|list|search|show` 已封装只读浏览。

## 5. QQ 机器人（薨机）命令与内置变量

来源 `Tianzi/ahainit.py`（模块挂载为 `Aha/modules/tianzi` 时生效；Aha 消息匹配大小写不敏感、`fullmatch`）：

| 命令 | 行为 |
|---|---|
| `不发 填字 <模板>` | 运行填字并回复结果（也可回复某条消息再发，此时该消息文本作为 `reply` 字段）；输出和谐后发送，H 提示另发一条 |
| `不发 填字 -V <模板>` | 同上，但先去掉单个换行及其后的行首空格（把多行拼起来，适合手机输入） |
| `不发 填字同上` | 重跑本群上一条填字（重启后无记录则提示） |
| `不发 填字同上 <每行 变量名=值>` | 带变量覆盖重跑上一条（`tianzi_core(..., initial_vars=variants)`，相当于预置 `[[<变量]]` 的值） |
| `不发 填字同上是啥` / `…是什么` | 查看本群上一条填字原文 |
| `不发 查词库 <词库名>` | 发送词库元数据；不存在时给模糊/包含建议；**无参已禁用** |
| `不发 查词 <词库>.<列>{条件}` | 查词，最多列 256 个结果（超 4000 字截断）；不带条件需写 `{我确实就是要不带参查词}` |
| `不发 填字调用栈` | 看最近一次填字的调用栈 |
| `不发 帮助 填字` | 返回手册链接 `https://tianzi.hongbot.icu/howto` |
| 撤回机器人消息 | 若被回复的那条消息被撤回，机器人会撤回对应输出（最近 3 条） |

QQ 运行时注入的变量（仅 QQ 端，网页 API 没有）：

- 内部值字段 `QQAPI` 与 `qq`：`uid`（发消息者 QQ）、`gid`（群号，私聊为空串）、`reply`（被回复消息的纯文本，没有则为空串）。
- 内部值字段 `sys`：`time`（`time.time()` 浮点秒）。
- 用法示例（来自别名表）：`[[=last=qq.reply.split()[0][-1] ]]`、`[[<<qq:reply]]`。

其他行为：

- 连续多次「不发 填字」内容完全相同时提示改用「同上」；连续多次无参「同上」达 100 次提示去网页端（仅 QQ，仅提示不拦）。
- 与其他机器人互相触发时有熔断机制（`fused()`），普通写模板不用关心。
- 随机 1/50 概率附送一条 `tips.txt` 的「你知道吗」。
- 输出经 `censor.py` 和谐；不会主动发 H 警告到网页 API。
- 命令输出里出现 `不发 填字` 会触发「自己吓自己~」彩蛋。

## 6. 用 `curl` 快速自测

```bash
# 运行模板
curl -s -X POST 'https://tianzi.hongbot.icu/api/tianzi' \
  -H 'Content-Type: application/json' \
  --data-binary '{"cmd":"今天[[早 午 晚]]饭吃[[报菜名]]"}'

# 带调用栈 / 语法树
curl -s -X POST 'https://tianzi.hongbot.icu/api/tianzi' \
  -H 'Content-Type: application/json' \
  --data-binary '{"cmd":"[[词{=2}]]","stack":true}'

# 词库名列表与元数据（注意 URL 编码）
curl -s 'https://tianzi.hongbot.icu/api/lex/list'
curl -s 'https://tianzi.hongbot.icu/api/lex/jsonmeta/%E8%AF%8D'

# 灵感
curl -s 'https://tianzi.hongbot.icu/api/inspirations/random'
```

注意：Cloudflare 会拦 Python 默认 `Python-urllib` User-Agent（403），脚本里请带普通 `User-Agent`；本机访问失败时按全局说明可走 Clash 代理 `http://127.0.0.1:7897`。
