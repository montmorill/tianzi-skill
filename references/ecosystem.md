# 相关项目与生态（WFLing-seaer / 汉听圈）

## 核心项目

| 项目 | 地址 | 作用 | 与填字写作的关系 |
|---|---|---|---|
| **Tianzi** | <https://github.com/WFLing-seaer/Tianzi>（同步：<https://forgejo.hongbot.icu/WFLing/Tianzi>） | 填字引擎（`translator.py` 翻译器、`lexloader/` 词库加载与编译、`apiserver.py` 回环 API、`astprobe.py` 语法树、`ahainit.py` 薨机接入层、`docs/手册.md`、`docs/报错一览表.md`） | 一切语法的权威来源；可挂载为 `Aha/modules/tianzi/` 运行。注意 README 要求不得搬运/分叉到 hantingroup 等其他组织，衍生请按 WPU 协议。 |
| **TianziLexs** | <https://forgejo.hongbot.icu/WFLing/TianziLexs> | 词库源文件仓库（`*.tsv` / `*.csv`、`reserved/alias.tsv`、`compile.py`、`special/` 特殊编译器） | 所有 586 个线上词库的原始数据；写填字查词库时，本地这份源码可读全量词条与表头。GitHub 上 `WFLing-seaer/lexicons` 是同内容的词库仓库。 |
| **hongboticu** | <https://forgejo.hongbot.icu/WFLing/hongboticu> | 薨站源码（FastAPI，多虚拟主机）：`tianzi.hongbot.icu` 网页与 API、词库浏览/编辑（Forgejo PR）、灵感系统、用户系统、状态监控、短链、motalang 等；`LLM.md` 是完整的站点架构/接口说明 | 本 skill `references/api.md` 的接口全部来自它。 |
| **HongBot** | <https://github.com/WFLing-seaer/HongBot> | 薨机（Aha Bot 框架的模块集合）；填字模块即 `Tianzi` | QQ 命令（`不发 填字`、`不发 查词库` 等）在这里的 `modules/tianzi/ahainit.py`。 |

### 被 Tianzi 使用的库

| 项目 | 地址 | 作用 |
|---|---|---|
| **pinyinparser** | <https://github.com/WFLing-seaer/pinyinparser>（PyPI `pinyinparser`） | 拼音音位解析器：词库编译时把拼音列编码为 uint16 序列；查询 DSL 的 `:拼音` 与 `:/拼音正则/` 由它解析（Tianzi 启用 `BASIC | NE | EXT | EXT_NE | EXT2`，含 `?` `*` `0` `/` `&` 等扩展 token）。读 README 的 token 表可理解拼音通配写法。 |
| **rn2an** | <https://github.com/WFLing-seaer/rn2an> | 罗马数字 ↔ 阿拉伯数字（`requirements.txt` 依赖），支撑 `[[MM-MMXXVI]]`、`:ro` 等罗马数字类型。 |
| **valutil** | <https://github.com/WFLing-seaer/valutil> | 显示与值分离的数值对象 `Value`：字形（decimal/hexadecimal/unicode/roman/chinese）、形式、排版互转；支撑 `Format`/`ImmediateNumbers`/类型趋同。 |
| **cn2an** | PyPI（第三方） | 中文数字解析（依赖）。 |
| **THE_ULTIMATE_QUESTION_OF_LIFE_THE_UNIVERSE_AND_EVERYTHING** | <https://github.com/WFLing-seaer/THE_ULTIMATE_QUESTION_OF_LIFE_THE_UNIVERSE_AND_EVERYTHING> | 提供常数 `ANSWER`（42），`translator.py` 导入它做随机种子与彩蛋。 |
| **recheck-python** | <https://github.com/WFLing-seaer/recheck-python> | 正则复杂度检查（`schemas.py` 拒绝过于复杂的 `SRegex`/`SPinyinRegex`）。 |

### 相关词库项目

| 项目 | 地址 | 作用 |
|---|---|---|
| **HongDict** | <https://github.com/WFLing-seaer/HongDict> | 汉听圈旧词库整合（`word_dict.zlib_csv`、`word_dict_small.pkl`、`tianzi_dict.pkl`），不是填字 Lex 格式，仅在找现成词表时可参考。 |

> 线上词库以 tianzi.hongbot.icu 的 `/api/lex/list` 与 `/api/lex/jsonmeta/{name}` 为准；引擎行为以线上 API 实测为准（源码仓库的克隆可能比部署版本旧，例如 `jsonmeta` 路由在部署版上游存在）。
