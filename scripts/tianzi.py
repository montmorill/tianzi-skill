#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tianzi.py — 填字（Tianzi）写作辅助 CLI。

只依赖 Python 标准库。默认调用 https://tianzi.hongbot.icu 的公开 API：
  POST /api/tianzi                 运行填字模板
  GET  /api/lex/list               词库名列表
  GET  /api/lex/jsonmeta/{name}    词库元数据（列 / 组 / 查询 schema）
  GET  /api/inspirations/*         社区灵感模板（示例）

环境变量：
  TIANZI_BASE     站点基地址（默认 https://tianzi.hongbot.icu；本地回环可设为 http://127.0.0.1:47104）
  TIANZI_TIMEOUT  单次请求超时秒数（默认 60）
  HTTPS_PROXY     需要时由 urllib 自动识别（Clash: http://127.0.0.1:7897）

命令示例：
  python tianzi.py eval '今天[[早 午 晚]]饭吃[[报菜名]]'
  python tianzi.py eval -n 5 '[[词{=2}]]'
  python tianzi.py check '[[词{=2}]]' -n 5
  python tianzi.py lex search 菜
  python tianzi.py lex meta 词
  python tianzi.py lex test 词 ':zhishi' -n 5
  python tianzi.py lex test hanting '=2' --col def -n 5
  python tianzi.py insp random
  python tianzi.py insp search 打蚂蚁
  python tianzi.py insp show 2
  python tianzi.py url '今天[[早 午 晚]]饭吃[[报菜名]]'
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("TIANZI_BASE", "https://tianzi.hongbot.icu").rstrip("/")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) tianzi-skill/1.0"
TIMEOUT = float(os.environ.get("TIANZI_TIMEOUT", "60"))
EVAL_MIN_INTERVAL = 0.75  # 线上令牌桶 1.5 token/s
ERROR_RE = re.compile(r"E\d+(?:\.\d+)?")
_last_eval = 0.0

SCHEMA_HELP = {
    "SPinyin": "拼音 :pinyin（支持 ~汉字、[起:止] 位置、?. 通配）",
    "SPinyinRegex": "拼音正则 :/regex/",
    "SWordLength": "词长 =4 / =<4 / =>4 / =<=4 / =>=4 / =!=4",
    "SPath": "路径 /路径/*（子节点） 或 /路径/**（全部后代）",
    "SEnum": "枚举 #值#（-#值# 排除；可用值见列上的 enumvars）",
    "SPos": "行索引 #起..止（如 #0..3500）",
    "SRealNum": "数值比较 #>数值 #<=数值 #=数值 #!=数值",
    "SRegex": "正则 /regex/（RE2 全匹配）",
}


class ApiError(Exception):
    pass


# --------------------------------------------------------------------------- HTTP


def _request(method: str, url: str, payload: dict | None = None, *, timeout: float | None = None) -> tuple[int, bytes]:
    headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            detail = ""
            try:
                parsed = json.loads(body.decode("utf-8", "replace"))
                if isinstance(parsed, dict):
                    detail = str(parsed.get("detail") or parsed.get("msg") or "")
            except Exception:  # noqa: BLE001
                detail = body.decode("utf-8", "replace")[:300]
            if e.code == 429:
                raise ApiError(
                    "HTTP 429 请求过多（令牌桶限流）：请等待后重试；连续触发 429 会被封 IP 1 小时。"
                    + (f"\n服务端消息：{detail}" if detail else "")
                ) from None
            if e.code == 503:
                raise ApiError("HTTP 503 服务器散热中（全局限流）：请五分钟后再试。" + (f"\n服务端消息：{detail}" if detail else "")) from None
            if e.code == 403:
                raise ApiError(
                    "HTTP 403 被拒绝：可能被限流封禁（约 1 小时），或请求被 Cloudflare / 站点安全规则拦截。"
                    + (f"\n服务端消息：{detail}" if detail else "")
                ) from None
            raise ApiError(f"HTTP {e.code} {url}\n{detail}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt == 0:
                time.sleep(1.0)
                continue
            if isinstance(e, TimeoutError):
                raise ApiError(f"请求超时（{TIMEOUT:g}s）：{url}\n可调大 TIANZI_TIMEOUT。") from None
            reason = getattr(e, "reason", e)
            raise ApiError(
                f"网络请求失败：{url}\n  {reason!r}\n"
                "  检查网络；如需要可设置 HTTPS_PROXY=http://127.0.0.1:7897（Clash）。"
            ) from None


def _get_json(path: str, timeout: float | None = None):
    url = BASE + path
    status, body = _request("GET", url, timeout=timeout)
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError as e:
        raise ApiError(f"服务端返回的不是合法 JSON（HTTP {status}）：{body[:200]!r}") from e


def _eval_endpoint() -> tuple[str, bool]:
    """返回 (URL, 是否回环 API)。"""
    if ":47104" in BASE or BASE.startswith("http://127.0.0.1") or BASE.startswith("http://localhost"):
        return BASE + "/tianzi", True
    return BASE + "/api/tianzi", False


def api_eval(cmd: str, want_stack: bool = False) -> dict:
    """运行一次填字。返回统一结构：msg, callstack, ast, raw。"""
    global _last_eval
    wait = EVAL_MIN_INTERVAL - (time.monotonic() - _last_eval)
    if wait > 0:
        time.sleep(wait)
    url, loopback = _eval_endpoint()
    try:
        if loopback:
            _, body = _request("POST", url, {"cmd": cmd, "ast": bool(want_stack)})
        else:
            payload = {"cmd": cmd}
            if want_stack:
                payload["stack"] = True
            _, body = _request("POST", url, payload)
    finally:
        _last_eval = time.monotonic()
    try:
        raw = json.loads(body.decode("utf-8"))
    except ValueError as e:
        raise ApiError(f"填字接口返回非 JSON：{body[:300]!r}") from e
    if not isinstance(raw, dict):
        raise ApiError(f"填字接口返回了意外结构：{raw!r}")
    if loopback:
        msg = raw.get("ret", "")
        stack = raw.get("cs", "")
        ast = raw.get("ast")
        status = raw.get("status") or {}
        hints = status.get("hints") or []
        errno = raw.get("errno", 0)
        errmsg = raw.get("msg", "")
    else:
        msg = raw.get("msg", "")
        stack = raw.get("callstack", "")
        ast = raw.get("ast")
        hints = []
        errno = raw.get("errno", 0)
        errmsg = raw.get("msg", "") if errno else ""
    if errno and not msg:
        msg = f"服务端错误 errno={errno}: {errmsg}"
    return {"msg": str(msg), "callstack": stack, "ast": ast, "hints": list(hints), "errno": errno, "raw": raw}


def _lex_names() -> list[str]:
    data = _get_json("/api/lex/list")
    names = data.get("names") if isinstance(data, dict) else None
    if not isinstance(names, list):
        raise ApiError(f"/api/lex/list 返回结构异常：{str(data)[:200]}")
    return names


def _lex_meta(name: str) -> dict:
    quoted = urllib.parse.quote(name, safe="")
    return _get_json(f"/api/lex/jsonmeta/{quoted}")


def _suggest(name: str, names: list[str], limit: int = 8) -> list[str]:
    out: list[str] = []
    contain = [n for n in names if name and name.lower() in n.lower()]
    for n in contain[:limit]:
        if n not in out:
            out.append(n)
    for n in difflib.get_close_matches(name, names, n=limit, cutoff=0.4):
        if n not in out:
            out.append(n)
    return out[:limit]


# --------------------------------------------------------------------------- 输出工具


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def _dump(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _truncate(text: str, limit: int) -> str:
    text = text.replace("\r\n", "\n")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _read_template(args) -> str:
    if getattr(args, "file", None):
        with open(args.file, "r", encoding="utf-8-sig") as f:
            return f.read().strip("\n")
    parts = getattr(args, "template", None)
    if parts in (None, [], ["-"]):
        return sys.stdin.read().strip("\n")
    if isinstance(parts, str):
        text = parts
    else:
        text = " ".join(parts)
    if text == "-":
        return sys.stdin.read().strip("\n")
    return text


def _error_codes(text: str) -> list[str]:
    # 只在内容里出现 E 数字时返回（避免误报普通英文单词）
    return sorted(set(ERROR_RE.findall(text)))


def _print_hits(hits: list[str], limit: int = 8) -> None:
    if hits:
        print("猜你想找：" + "、".join(f"「{h}」" for h in hits))


# --------------------------------------------------------------------------- 子命令：eval / check / url


def _run_eval(cmd: str, times: int, want_stack: bool, as_json: bool, check_mode: bool) -> int:
    if times < 1:
        raise ApiError("-n/--times 必须 >= 1")
    bad = 0
    shown_template = False
    for i in range(times):
        res = api_eval(cmd, want_stack=want_stack)
        msg = res["msg"]
        codes = _error_codes(msg)
        has_err = bool(codes)
        if as_json:
            print(json.dumps(res["raw"], ensure_ascii=False))
            if has_err:
                bad += 1
            continue
        if not shown_template and (check_mode or times > 1):
            print(f"模板：{_truncate(cmd, 300)}")
            shown_template = True
        prefix = f"[{i + 1}] " if times > 1 else ""
        if check_mode:
            tag = "OK " if not has_err else "ERR"
            code_txt = ("  " + ",".join(codes)) if codes else ""
            print(f"{prefix}{tag}{code_txt} => {_truncate(msg, 400)}")
        else:
            print(f"{prefix}{msg}")
        if want_stack:
            if res["callstack"]:
                print(f"{prefix}  调用栈: {res['callstack']}")
            if res["ast"] is not None:
                print(f"{prefix}  AST: {_truncate(json.dumps(res['ast'], ensure_ascii=False), 2000)}")
        for hint in res["hints"]:
            print(f"{prefix}  提示: {hint}")
        if has_err:
            bad += 1
    if check_mode and not as_json:
        print()
        if bad:
            print(f"结果：{times} 次中有 {bad} 次返回错误码，请检查模板。")
            return 1
        print(f"结果：{times} 次均未发现错误码。")
    elif bad and not as_json:
        return 1
    return 0


def cmd_eval(args) -> int:
    cmd = _read_template(args)
    if not cmd.strip():
        raise ApiError("模板为空")
    return _run_eval(cmd, args.times, args.stack, args.json, check_mode=False)


def cmd_check(args) -> int:
    cmd = _read_template(args)
    if not cmd.strip():
        raise ApiError("模板为空")
    return _run_eval(cmd, args.times, args.stack, args.json, check_mode=True)


def cmd_url(args) -> int:
    cmd = _read_template(args)
    print("https://tianzi.hongbot.icu/?demotext=" + urllib.parse.quote(cmd, safe=""))
    return 0


# --------------------------------------------------------------------------- 子命令：lex


def cmd_lex_search(args) -> int:
    names = _lex_names()
    kw = " ".join(args.keyword).strip()
    if not kw:
        print(f"共 {len(names)} 个词库：")
        print("\n".join(names))
        return 0
    hits = [n for n in names if kw.lower() in n.lower()]
    if args.json:
        _dump({"count": len(names), "keyword": kw, "matches": hits})
        return 0
    print(f"共 {len(names)} 个词库，名称包含「{kw}」的有 {len(hits)} 个" + ("：" if hits else "。"))
    for n in hits:
        print(("* " if n == kw else "  ") + n)
    if not hits:
        sug = _suggest(kw, names)
        _print_hits(sug)
    return 0


def _fmt_columns(meta: dict) -> tuple[str, list[str]]:
    cols = meta.get("columns") or []
    names = [str(c.get("name", "")) for c in cols if isinstance(c, dict)]
    default = next(
        (str(c.get("name")) for c in cols if isinstance(c, dict) and str(c.get("type", "")).lower().startswith("plaintext")),
        names[0] if names else "",
    )
    lines = []
    for c in cols:
        if not isinstance(c, dict):
            continue
        group = c.get("group")
        if isinstance(group, dict) and group:
            parts = []
            for g, allowed in group.items():
                if allowed is None:
                    parts.append(str(g))
                elif isinstance(allowed, (list, tuple)):
                    parts.append(f"{g}!({','.join(map(str, allowed))})")
                else:
                    parts.append(f"{g}!{allowed}")
            gtxt = "；".join(parts)
        else:
            gtxt = "-"
        line = f"  - {c.get('name')} ({c.get('type')})   组：{gtxt}"
        enumvars = c.get("enumvars")
        if isinstance(enumvars, list) and enumvars:
            vals = "、".join(f"#{v}#" for v in enumvars)
            line += f"   枚举：{vals}"
        lines.append(line)
    return default, lines


def cmd_lex_meta(args) -> int:
    name = args.name
    try:
        meta = _lex_meta(name)
    except ApiError as e:
        if "404" not in str(e):
            raise
        names = _lex_names()
        print(f"词库不存在：「{name}」")
        _print_hits(_suggest(name, names))
        return 1
    if args.json:
        _dump(meta)
        return 0
    default_col, col_lines = _fmt_columns(meta)
    schemas = meta.get("schemas") or []
    fileinfo = meta.get("file") or {}
    size = fileinfo.get("size_bytes")
    size_txt = f"（{size / 1024 / 1024:.2f} MB）" if isinstance(size, (int, float)) else ""
    print(f"词库：{meta.get('name', name)}")
    print(f"词头数：{meta.get('headword_count', '?')}")
    print(f"文件：{fileinfo.get('path', '?')}{size_txt}")
    print("列（用 `.列名` 选择输出列）：")
    print("\n".join(col_lines) if col_lines else "  （无）")
    print("查询组 / Schema（用 `@组名` 指定组）：")
    if not schemas:
        print("  （无可用查询条件）")
    for s in schemas:
        if not isinstance(s, dict):
            continue
        print(f"  - {s.get('name')}：{', '.join(map(str, s.get('types') or []))}")
        for t in s.get("types") or []:
            if t in SCHEMA_HELP:
                print(f"      {t} → {SCHEMA_HELP[t]}")
    print()
    print(f"默认输出列：{default_col or '(首个列)'}")
    print(f"示例：[[{name}]]   [[{name}.{default_col or '列名'}]]   [[{name}{{=2}}]]")
    print(f"抽样：python tianzi.py lex test {name} '=2' -n 5")
    return 0


def cmd_lex_test(args) -> int:
    name = args.name
    names = _lex_names()
    if name not in names:
        print(f"词库不存在：「{name}」")
        _print_hits(_suggest(name, names))
        return 1
    col = args.col or None
    if col:
        meta = _lex_meta(name)
        col_names = [str(c.get("name")) for c in (meta.get("columns") or []) if isinstance(c, dict)]
        if col not in col_names:
            print(f"词库「{name}」没有列「{col}」。可选列：{', '.join(col_names)}")
            return 1
    query = args.query if args.query is not None else ""
    expr = f"[[{name}{'.' + col if col else ''}{'{' + query + '}' if query else ''}]]"
    if args.json:
        return _run_eval(expr, args.times, False, True, check_mode=False)
    if not query:
        print("（未指定条件：随机抽取该词库任意词条）")
    print(f"抽样 {args.times} 次：")
    return _run_eval(expr, args.times, False, False, check_mode=True)


# --------------------------------------------------------------------------- 子命令：insp


def _fmt_insp(item: dict, full: bool) -> str:
    likes, dislikes = item.get("likes", 0), item.get("dislikes", 0)
    title = item.get("title") or "(无标题)"
    head = f"#{item.get('id')} {title}  [赞{likes} 踩{dislikes}]"
    if item.get("parent_id") is not None:
        head += f"  （仅结果，归属 #{item.get('parent_id')}）"
    out = [head]
    instr = item.get("instruction") or ""
    if instr:
        out.append("指令：")
        out.append(instr if full else _truncate(instr, 600))
    result = item.get("result")
    if result:
        out.append("结果示例：")
        out.append(result if full else _truncate(result, 300))
    return "\n".join(out)


def _fetch_items(ids: list[int]) -> list[dict]:
    if not ids:
        return []
    out: list[dict] = []
    for i in range(0, len(ids), 50):
        chunk = ids[i : i + 50]
        data = _get_json("/api/inspirations/items?ids=" + ",".join(map(str, chunk)))
        out.extend(data.get("items") or [])
    return out


def cmd_insp(args) -> int:
    action = args.action
    if action == "random":
        rnd = _get_json("/api/inspirations/random")
        items = _fetch_items([rnd["id"]])
        if not items:
            print("没有找到该灵感（可能已删除）。")
            return 1
        if args.json:
            _dump(items[0])
        else:
            print(_fmt_insp(items[0], args.full))
        return 0
    if action == "show":
        items = _fetch_items([args.id])
        if not items:
            print(f"没有找到灵感 #{args.id}。")
            return 1
        if args.json:
            _dump(items[0])
        else:
            print(_fmt_insp(items[0], True))
        return 0
    if action == "list":
        data = _get_json(f"/api/inspirations/ids?offset=0&limit={args.limit}")
        items = _fetch_items(list(data.get("ids") or []))
        if args.json:
            _dump(items)
            return 0
        for item in items:
            print(_fmt_insp(item, args.full))
            print("-" * 40)
        return 0
    if action == "search":
        kw = args.keyword.strip().lower()
        seen: list[int] = []
        offset = 0
        while len(seen) < 500:
            data = _get_json(f"/api/inspirations/ids?offset={offset}&limit=100")
            ids = list(data.get("ids") or [])
            seen.extend(ids)
            if not data.get("has_more") or not ids:
                break
            offset += len(ids)
        matches: list[dict] = []
        for item in _fetch_items(seen):
            hay = "\n".join(str(item.get(k) or "") for k in ("title", "instruction", "result")).lower()
            if kw in hay:
                matches.append(item)
            if len(matches) >= args.limit:
                break
        if args.json:
            _dump(matches)
            return 0
        if not matches:
            print(f"前 {len(seen)} 条灵感里没找到包含「{args.keyword}」的模板。")
            return 1
        for item in matches:
            print(_fmt_insp(item, args.full))
            print("-" * 40)
        return 0
    raise ApiError(f"未知灵感动作：{action}")


# --------------------------------------------------------------------------- argparse


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tianzi.py",
        description="填字（Tianzi）写作辅助：运行/检查模板、查词库与元数据、浏览灵感模板。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python tianzi.py eval '今天[[早 午 晚]]饭吃[[报菜名]]'\n"
            "  python tianzi.py eval -n 5 '[[词{=2}]]'\n"
            "  python tianzi.py check '[[词{:zhishi}]]' -n 5\n"
            "  python tianzi.py lex search 菜\n"
            "  python tianzi.py lex meta 报菜名\n"
            "  python tianzi.py lex test 词 ':zhishi' -n 5\n"
            "  python tianzi.py insp random\n"
        ),
    )
    sub = p.add_subparsers(dest="command", required=True)

    pe = sub.add_parser("eval", aliases=["run"], help="运行填字模板（可重复抽样）")
    pe.add_argument("template", nargs="*", help="模板文本；省略或 '-' 时读标准输入；也可用 -f 指定文件")
    pe.add_argument("-f", "--file", help="从 UTF-8 文件读取模板")
    pe.add_argument("-n", "--times", type=int, default=1, help="重复运行次数（抽样；默认 1）")
    pe.add_argument("--stack", action="store_true", help="附带调用栈与语法树")
    pe.add_argument("--json", action="store_true", help="输出原始 JSON")
    pe.set_defaults(func=cmd_eval)

    pc = sub.add_parser("check", help="抽样运行并检查输出里的 E 错误码")
    pc.add_argument("template", nargs="*", help="模板文本；省略或 '-' 时读标准输入；也可用 -f 指定文件")
    pc.add_argument("-f", "--file", help="从 UTF-8 文件读取模板")
    pc.add_argument("-n", "--times", type=int, default=3, help="抽样次数（默认 3）")
    pc.add_argument("--stack", action="store_true", help="附带调用栈与语法树")
    pc.add_argument("--json", action="store_true", help="输出原始 JSON")
    pc.set_defaults(func=cmd_check)

    pu = sub.add_parser("url", help="生成网页预览链接（?demotext=）")
    pu.add_argument("template", nargs="*", help="模板文本；省略或 '-' 时读标准输入")
    pu.add_argument("-f", "--file", help="从 UTF-8 文件读取模板")
    pu.set_defaults(func=cmd_url)

    pl = sub.add_parser("lex", help="词库：搜索 / 元数据 / 抽样测试")
    lsub = pl.add_subparsers(dest="lex_cmd", required=True)

    pls = lsub.add_parser("search", help="按关键词搜索词库名（不给关键词列出全部）")
    pls.add_argument("keyword", nargs="*", help="关键词（子串，不区分大小写）")
    pls.add_argument("--json", action="store_true", help="输出 JSON")
    pls.set_defaults(func=cmd_lex_search)

    plm = lsub.add_parser("meta", help="查看词库元数据（列、组、可用查询语法）")
    plm.add_argument("name", help="词库名（如 词、报菜名、hanting、行政区划）")
    plm.add_argument("--json", action="store_true", help="输出原始 JSON")
    plm.set_defaults(func=cmd_lex_meta)

    plt = lsub.add_parser("test", help="用 [[词库{条件}]] 抽样测试查询或列")
    plt.add_argument("name", help="词库名")
    plt.add_argument("query", nargs="?", default="", help="查询 DSL 条件（不含花括号，如 '=2&:shi' 或 '#地级市#'）；省略则任意抽样")
    plt.add_argument("--col", help="输出列名（默认第一个 PlainText 列）")
    plt.add_argument("-n", "--times", type=int, default=5, help="抽样次数（默认 5）")
    plt.add_argument("--json", action="store_true", help="输出 JSON 行")
    plt.set_defaults(func=cmd_lex_test)

    pi = sub.add_parser("insp", help="浏览社区灵感模板（只读）")
    isub = pi.add_subparsers(dest="action", required=True)
    pir = isub.add_parser("random", help="随机看一条赞多于踩的灵感")
    pir.add_argument("--full", action="store_true", help="不截断指令与结果")
    pir.add_argument("--json", action="store_true", help="输出 JSON")
    pil = isub.add_parser("list", help="列出当前热门/最新灵感")
    pil.add_argument("--limit", type=int, default=5, help="条数（默认 5，最大 50）")
    pil.add_argument("--full", action="store_true", help="不截断指令与结果")
    pil.add_argument("--json", action="store_true", help="输出 JSON")
    pish = isub.add_parser("show", help="按 ID 查看灵感")
    pish.add_argument("id", type=int, help="灵感 ID")
    pish.add_argument("--json", action="store_true", help="输出 JSON")
    pish.set_defaults(full=True)
    pis = isub.add_parser("search", help="在前 500 条灵感里按关键词搜索模板")
    pis.add_argument("keyword", help="关键词（搜标题/指令/结果）")
    pis.add_argument("--limit", type=int, default=5, help="最多显示条数（默认 5）")
    pis.add_argument("--full", action="store_true", help="不截断指令与结果")
    pis.add_argument("--json", action="store_true", help="输出 JSON")
    for x in (pir, pil, pish, pis):
        x.set_defaults(func=cmd_insp)
    return p


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except ApiError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
