# 词库（Lexicon）与查询 DSL 参考

线上词库约 586 个，随 `TianziLexs` 仓库更新并热编译到引擎。**不要凭记忆猜词库名、列名或支持的查询条件**——用下面两个公开接口或 `scripts/tianzi.py` 查：

- 词库名列表：`GET https://tianzi.hongbot.icu/api/lex/list`（公开）
- 词库元数据：`GET https://tianzi.hongbot.icu/api/lex/jsonmeta/{词库名}`（公开；词库名需 URL 编码）
- 网页浏览：<https://tianzi.hongbot.icu/> 右上「词库」面板（完整元数据/内容/源文件需登录 + 人机验证）
- 在线手册：<https://tianzi.hongbot.icu/howto> 的「词库扩展语法」一节

```bash
python scripts/tianzi.py lex search 菜
python scripts/tianzi.py lex meta 词
python scripts/tianzi.py lex test 词 ":zhishi" -n 5
python scripts/tianzi.py lex test hanting "=2" --col def -n 5
```

## 1. 读 `jsonmeta` 元数据

`GET /api/lex/jsonmeta/{name}` 返回：

```json
{
  "name": "hanting",
  "headword_count": 15170,
  "file": {"path": "...", "size_bytes": 1156942, "mtime": 1795009708.3, "mtime_iso": "..."},
  "ram_bytes": 2260792,
  "columns": [
    {"name": "word", "type": "PlainTextS", "group": {"词": null}},
    {"name": "length", "type": "Length8", "group": {"词": null}},
    {"name": "id", "type": "PlainText", "group": {"编号": null}},
    {"name": "category", "type": "Enum8", "group": {"备考建议": null}, "enummap": {"1": 1, "3": 2, "2": 3, "0": 4}},
    {"name": "src", "type": "Enum8", "group": {"来源": null}, "enummap": {"P": 1, "Y": 2, "H": 3, "W": 4, "L": 5}},
    {"name": "flag", "type": "Enum8", "group": null, "enummap": {"0": 1, "2": 2, "1": 3}},
    {"name": "pinyin", "type": "Pinyin", "group": {"词": null}},
    {"name": "def", "type": "PlainText", "group": {"解释": null}},
    {"name": "example", "type": "PlainText", "group": {"例句": null}}
  ],
  "schemas": [
    {"name": "词", "types": ["SPinyinRegex", "SPinyin", "SWordLength", "SPos", "SRegex"]},
    {"name": "编号", "types": ["SWordLength", "SPos", "SRegex"]},
    {"name": "备考建议", "types": ["SEnum"]},
    {"name": "来源", "types": ["SEnum"]},
    {"name": "解释", "types": ["SWordLength", "SPos", "SRegex"]},
    {"name": "例句", "types": ["SWordLength", "SPos", "SRegex"]}
  ]
}
```

要点：

- **`columns[].name` 才是列名**（`[[hanting.def{=2}]]`），中文如 `解释` 是**组名/显示标签**，不是列名；写错列报 E43.2。`group` 为 `null` 表示该列不参与任何查询组；`group: {"组": null}` 表示属于该组且允许组内所有 schema；`{"组": ["SPinyin"]}` 表示只允许列出的 schema。
- 不写 `.列名` 时，输出默认是**第一个 `PlainText` 列**（通常 `main` / `word`）。`[[词库名.列名]]` 可以取任何列（包括 `length`、`拼音`、`def` 等）。
- `schemas` 列出每个**组**支持哪些查询 schema（上表 `types`）。查询段末尾 `@组名` 可指定用哪个组执行；不指定时引擎在所有组的 schema 里依次尝试。
- 枚举列（`Enum*` / `EBMP*`）在 `columns[].enummap` 下发可选值：`{值字符串: 内部编码}`。写 `#值#` 时用 **key**（如 `#地级市#`、`#P#`），不是编码；非枚举列该字段为 `null`。`lex meta` 文本输出也会列出每个枚举列的 `#值#`。
- **读取枚举列**（如 `[[hanting.src]]`、`[[行政区划.type]]`）返回的是枚举值字符串（`enummap` 的 key），不是内部编码。不要在模板里按编码做比较/分支；需要匹配时用 `#值#` 或与 `enummap` 的 key 比较。
- `schemas[].types` 的类名与语法对应见下表。

## 2. 查询 DSL 总览

词库域的完整写法：

```
[[词库名.列名{查询}]]

查询   := 或条件 ( '|' 或条件 )*
或条件 := 与条件 ( '&' 与条件 )*
与条件 := '!'? 段                     ! 优先级最高（只否定紧跟的一段）
段     := '(' 若干连续查询项 ')' ('@' 组名)?
        | 若干连续查询项 ('@' 组名)?
查询项 := :拼音 | :/拼音正则/ | =长度 | /路径/* | /路径/** | #枚举# | #起..止 | #数值比较 | /正则/
```

- 同一段里的多个查询项**直接拼接**（无需 `&`），表示**全部满足（与）**。
- `&` 显式与；`|` 或；`!` 取反整段（或整段括号）。
- 优先级 `!` > `&` > `|`；括号**只能整段分组、不能嵌套**，也不能用来改变运算顺序（请用德摩根律重写）。括号里可以写 `@组名`。
- `@组名` 放在每一段的末尾（括号外的 `@`，在 `&`/`|` 分隔之前）：如 `{#平#@平仄}`。
- **不要在 DSL 里随意加空格**：正则/枚举/路径的匹配都排除空格，空格会变成非法字符。`&` `|` 两侧的空格会被 strip 掉，但最稳妥是写紧凑，如 `=2&:zhishi`。
- 查询结果是**满足条件的词的行号集合**，每次求值随机取一行；没有结果报 `E51`；DSL 语法/不适用报 `E43.3`。
- **嵌套**：查询字符串在匹配 Schema 前会先求值其中嵌套的 `[[...]]`，所以正则、路径、`#枚举#`、`#起..止`、拼音 `~` 后面都可以嵌域，例如 `{/[[<城]]市/}`、`{/[[<省]]/[[<城]]市/**&#市辖区#}`、`{#[[<城]]#@city_name}`、`{#[[=int(r)-1]]..[[=r]]}`、`{:[-1:]~[[<字]]}`。需要手工列出白名单/手算前缀时，优先考虑用嵌套查询 + 变量推导。

### 常用组合例

```
[[词{=2}]]                         两字词
[[词{:shi}]]                       拼音是 shi 的单字词（一个音节默认对应一个汉字）
[[词{:zhishi}]]                    两字词，拼音 zhi shi（如「知识」）
[[词{:zhishi=2}]]                  两字 + 拼音 zhishi（=2 与 :zhishi 同段直接拼接即「与」）
[[词{:shi=1}]]                     单字 + 拼音 shi
[[词{=2&:shi}]]                    注意：两个条件都要满足；:shi 只配一个音节，这里通常 E51
[[词{=2&!/的/}]]                   两字且整词不是「的」
[[词{=2|:yi}]]                     两字 或 拼音 yi（或条件）
[[词{!:shi}]]                      拼音不是 shi（! 否定整段；花括号要包住 !）
[[hanting.def{=2}]]                取释义列（两字词条）
[[行政区划{#地级市#}]]             枚举
[[行政区划{/北京市/**}]]           路径子树
[[通规{#0..3500}]]                 索引前 3500 行
[[地名{=2}]]                       两字地名
```

## 3. 查询项（Schema）详解

引擎中的实现见 `Tianzi/lexloader/schemas.py`。

| 类名 | 语法 | 说明 / 例 |
|---|---|---|
| `SPinyin` | `:拼音` | 按 `pinyinparser` 解析拼音（BASIC/NE/EXT/EXT_NE/EXT2 全部 token）。支持多音节连写、带声调符号或数字标调、分隔符 `'` `-` 等。例 `:zhishi`、`:zhi'shi`、`:nǐ`、`:ni3`、`:lü4`。`~汉字` 用 pypinyin 把汉字转成拼音再匹配；前面可加音节索引 `[起:止]`（可省略，可负），如 `[[词{:[:1]~打}]]`（首音节是 da 的词）、`[[一-九>last]][[词{:[-1:]~[[<last]]}]]`（末音节与已定义变量同音）。注意 `~` 后面给多字串时当前线上实现可能报 `E09 填词失败：ValueError`，优先传单字或变量。 |
| `SPinyin` 通配 | `?.` / `?..` 等 | 声、韵、(调) 三位分别指定：`?` 通配该位、`.` 精确匹配、`/` 忽略该位；两位时声调视为 `.`（要控制声调写三位如 `?..`）。注意拼音声母是完整解析的（`z` 与 `zh` 不同），首字母相同需用通配。手册实测可用的示例：`[[词{:?.zs}]]`（返回如「珠算」）。还有「通配位 + 音素 token」的写法（token 名来自 pinyinparser，如 `zh`、`ang`、`z`），复杂需求请先 `lex test` 实测。 |
| `SPinyinRegex` | `:/正则/` | 对拼音编码做正则（需词库有 `Pinyin` 列）。很少直接使用；用 RE2 风格限制复杂度，见 `schemas.py` 的 `SPinyinRegex`。 |
| `SWordLength` | `=4` `=<4` `=>4` `=<=4` `=>=4` `=!=4` | 词长 等于 / 小于 / 大于 / 小于等于 / 大于等于 / 不等于。也可用于非「词」列（组里有 PlainText 列即可），如 `[[hanting.def{=2}]]` 的「解释」长度。 |
| `SPath` | `/路径/*` 或 `/路径/**` | 层级路径查询（需要 ID / parent / name 三列）：`/*` 直接子节点，`/**` 所有后代。例 `[[行政区划{/北京市/**}]]` → 北京市下辖全部节点；`/辽宁省/沈阳市/**`。路径按 `/` 分段精确匹配节点名。 |
| `SEnum` | `#值#`，排除 `-#值#` | 枚举列精确匹配（列类型 EN*/EBMP*）。可用值见 jsonmeta 里该列的 `enummap`（key 就是值，如 `#地级市#`、`#P#`）。多个枚举列时用 `@组名` 选组。 |
| `SPos` | `#起..止` | **行索引**切片（用于「只要前 N 行/某个区间」，常见于通规、平水韵字等）。起止都可省略，如 `#0..3500`、`#..100`、`#3500..`。 |
| `SRealNum` | `#op数值` | 数值列比较，`op` 可省略（=），支持 `<` `>` `=` `>=` `<=` `!=`，如 `#>0` `#<=10` `#=5` `#!=3`。 |
| `SRegex` | `/regex/` | RE2 引擎**全匹配**（实际包上 `^…$`），如 `/萌萌.+/`。支持 `\uXXXX`/`\UXXXXXXXX` 转义；过于复杂的正则会被 `recheck` 拒绝（MemoryError）。 |

补充：

- 某词库支持哪些项取决于它的列与 `schemas` 元数据。例如只有 `main.pts` 一个文本列的简单词库支持 `SWordLength`、`SPos`、`SRegex`；带 `pinyin.py` 列的还支持 `SPinyin`/`SPinyinRegex`；带枚举列的支持 `SEnum`；带父子 ID 列的支持 `SPath`；带数值列的支持 `SRealNum`。
- 多个同名/不同组冲突时（比如 hanting 里 `词` 组和 `解释` 组都支持 `SWordLength`），不写 `@组` 时所有组合法 schema 都会参与尝试，匹配到的第一个生效；要精确限定就 `{=2@解释}` 这样写。
- 词库查询有**抽样缓存**：每次 `query_some` 最多取 4096 个候选（随机），`query_pop` 从缓存随机取，缓存空了再取一批。因此对结果分布不要做精确假设；想验证条件是否合理就多抽样几次（`lex test ... -n 10`）。

## 4. 常见报错与排查

| 输出 | 原因 | 处理 |
|---|---|---|
| `… - 没有名为「X」的词库。(E43.1)` | 词库名不存在（或写错） | `lex search` 查名字；词库名不支持嵌套 `[[...]]`，也不要有空格 |
| `… - 词库「X」没有名为「Y」的列。(E43.2)` | 列名写错，或把组名当列名 | `lex meta X` 看 `columns[].name` |
| `… - Schemas「…」不适用于词库「X」。(E43.3)` | 该词库没有这种查询项 / 语法不合法（比如空格、括号嵌套、条件写到 `{}` 外、把 `!` 写成 `!{...}`） | 看 `lex meta X` 的 `schemas`；`{}` 包住整个 DSL（`[[词{!:shi}]]` 而不是 `[[词{!{:shi}}]]`） |
| `… - 没有符合条件的词。(E51)` | 查询合法但没有匹配行（也可能是条件太苛刻） | 放宽条件，如先 `lex test X "=1"` 再组合 |
| `… - 填词失败：… (E09)` | 查询执行内部异常（罕见） | 简化查询重试 |

## 5. 别名表（`reserved/alias.tsv`）

- 线上列表里 `alias` 字段描述的是特殊保留表「别名表」（`reserved/alias.tsv`，两列无表头：键→模板）。
- 填字域在最后兜底阶段（Alias 翻译器）会把整个域内容当别名键查表，命中则展开并继续翻译。
- 已有别名示例：`一`→`[[通规{#0..3500}]]`、`二`→`[[通规{#3500..6500}]]`、`平声字`→`[[平水韵字{#平#@平仄}]]`、`hyw`→`[[通规{:he}]][[通规{:yi}]][[通规{:wei}]]`、`看起来像中餐`→`[[荤素]][[单字双食材烹饪方法]][[荤素]]`、`大工名词`→`[[大工词表{#名词#}]]` 等（以实际源文件为准，`TianziLexs/reserved/alias.tsv` 本地可读）。
- 别名表不在 `/api/lex/list` 的 `names` 里，只作为 `alias` 描述返回。

## 6. 词库源文件格式（TianziLexs，进阶）

词库源文件在 `TianziLexs` 仓库根目录（`*.tsv` / `*.csv`，UTF-8，首行表头），由 `compile.py` 编译为 `.pq`。编译模块实时取 `Tianzi/lexloader/`：

```bash
python compile.py --compiler-dir ../Tianzi/lexloader [--force] [--dry-run] [源文件 ...]
# 或挂载为 tianzi/lexloader/lexicons/ 子模块后直接 python compile.py
```

表头单元格语法（`lexloader/headparser.py`、`pqcompile.py`）：

```
[顶层组]{组名[!Schema 或 !(Schema1;Schema2)][;第二个组]}列名.类型[JIT列名.类型;...]@AOT列名.类型[...]
* 前缀：该列为排序键（多个排序键须同序）
@ 前：主列（数据来自源文件）以及可选的锚定 JIT 派生列（如 length.l8 从 words 派生）
@ 后：AOT 派生列（从主列自动推导，如 pinyin.py 从 word.pts 推导）；未写组名时沿用主列第一个组
```

- 例：`{词}main.pts[length.l8]@拼音.py` → 主列 `main`（PlainTextS）、JIT `length`（Length8）、AOT `拼音`（Pinyin），同属组 `词`。
- 例：`{路径}ID.u16s  {路径}parent.u16  {层级}level.u8  {行政代码}cad.pt  {类型}type.en8  *{路径;词}name.PT@{词}pinyin.py`（行政区划.tsv）。
- 类型（大小写不敏感）：`PT`/`PTS`（文本，S 为可二分排序版）、`B`、`U8/I8/U16/I16/U32/I32/U64/I64`（及 `S` 后缀）、`F32/F64`、`C64/C128`、`EN8/EN16/EN32/EN64`（枚举）、`EBMP8..64`（枚举位图）、`PY`（拼音，由 pinyinparser 解析源字符串）；JIT 类型 `L8/L16/L32/L64`（长度，从文本列派生）。
- 组与 schema 的绑定由引擎按类型自动判定（`Schemas.__init__` / `scmatch`）；组上写 `!Schema` 可限制只允许某些 schema。
- `reserved/alias.tsv` 是特殊保留词库，两列（键、模板），无需表头。
- 线上改词库（`/api/lex/*` 的编辑/新建/删除接口，见 `references/api.md`）需要登录 + Turnstile + Forgejo 授权，动作只是向 Forgejo 仓库开/追加 PR；合并后由自动编译任务生成 `.pq` 才生效。作为 Claude 作业时若只是**写填字**，直接读线上元数据即可，不需要修改词库。
