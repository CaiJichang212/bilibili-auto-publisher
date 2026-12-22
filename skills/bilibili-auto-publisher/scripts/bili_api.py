"""Bilibili API & biliup CLI orchestration layer.

Pure Python 3.10+ standard library only (zero third-party dependencies).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import core  # noqa: E402

HttpFn = Callable[..., dict[str, Any]]
CmdRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]
EventCallback = Callable[[dict[str, Any]], None]

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

NEGATIVE_TOPIC_WORDS: tuple[str, ...] = (
    "泛娱乐",
    "游戏",
    "鬼畜",
    "影视",
    "音乐",
    "短剧",
    "动物",
    "校园",
    "亲子",
    "摄影",
    "搞笑",
    "美食",
    "穿搭",
    "美妆",
    "舞蹈",
    "二次元",
    "动漫",
    "综艺",
    "明星",
    "恋爱",
    "情感",
    "萌宠",
    "旅行",
    "翻唱",
    "手办",
    "电竞",
    "原神",
    "王者",
    "星穹铁道",
    "崩坏",
    "体育",
    "足球",
    "篮球",
    "汽车",
)

POSITIVE_DOMAIN_RULES: tuple[tuple[str, float], ...] = (
    ("ai无限竞技场", 10.0),
    ("科技猎手", 9.0),
    ("vibe coding", 9.0),
    ("antigravity", 8.0),
    ("智能体", 7.0),
    ("agent", 7.0),
    ("人工智能", 7.0),
    ("ai", 6.0),
    ("gemini", 6.0),
    ("沙箱", 6.0),
    ("权限", 5.0),
    ("大模型", 5.0),
    ("编程", 5.0),
    ("开发", 4.5),
    ("软件", 4.0),
    ("开源", 4.5),
    ("科技", 5.0),
    ("科普", 4.0),
    ("代码", 4.0),
    ("程序员", 4.0),
    ("效率工具", 4.0),
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_+#.-]{2,}|[\u4e00-\u9fff]{2,}")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_ROUTINE_TRACING_RE = re.compile(r"\b(?:INFO|DEBUG|TRACE)\b")
_ERROR_SIGNAL_RE = re.compile(r"(?:\b(?:ERROR|WARN|FAIL|FAILED)\b|error|failed|失败|错误)", re.IGNORECASE)


def resolve_biliup_bin() -> str:
    """Resolve biliup binary path, preferring PATH then ~/.local/bin/biliup."""
    return shutil.which("biliup") or "/Users/lzc/.local/bin/biliup"


def parse_biliup_json_output(stdout: str) -> dict[str, Any]:
    """Extract the final JSON object from biliup stdout, ignoring Rust tracing logs."""
    text = (stdout or "").strip()
    if not text:
        raise ValueError("biliup output is empty; no JSON envelope found")

    try:
        direct = json.loads(text)
        if isinstance(direct, dict):
            return direct
    except json.JSONDecodeError:
        pass

    # Bottom-up single-line scan for standard single-line JSON envelopes.
    for raw_line in reversed(text.splitlines()):
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue

    # Multi-line / embedded JSON scan using raw_decode.
    decoder = json.JSONDecoder()
    last_obj: dict[str, Any] | None = None
    pos = 0
    n = len(text)
    while pos < n:
        idx = text.find("{", pos)
        if idx == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(text, idx)
            if isinstance(obj, dict):
                last_obj = obj
                pos = end_idx
                continue
        except json.JSONDecodeError:
            pass
        pos = idx + 1

    if last_obj is not None:
        return last_obj

    raise ValueError("No valid JSON object found in biliup output")


def _extract_json_error_summary(obj: dict[str, Any]) -> str:
    """Format a concise human-readable error message from a biliup/Bilibili JSON envelope."""
    parts: list[str] = []
    err_val = obj.get("error")
    if isinstance(err_val, dict):
        code = err_val.get("code") or err_val.get("result_code") or obj.get("result_code") or obj.get("code")
        msg = err_val.get("message") or err_val.get("msg") or ""
        details = err_val.get("details") or err_val.get("detail")
        if code not in (None, "", 0):
            parts.append(f"[{code}]")
        if msg:
            parts.append(str(msg).strip())
        if details:
            det_str = json.dumps(details, ensure_ascii=False) if isinstance(details, (dict, list)) else str(details).strip()
            if det_str and det_str not in " ".join(parts):
                parts.append(det_str)
    elif isinstance(err_val, str) and err_val.strip():
        code = obj.get("result_code") or obj.get("code")
        if code not in (None, "", 0):
            parts.append(f"[{code}]")
        parts.append(err_val.strip())
    else:
        code = obj.get("code")
        msg = obj.get("message") or obj.get("msg") or ""
        if code not in (None, "", 0) or obj.get("success") is False:
            if code not in (None, "", 0):
                parts.append(f"[code={code}]")
            if msg:
                parts.append(str(msg).strip())
    return " ".join(p for p in parts if p).strip()


def format_biliup_error(
    stdout: str | None,
    stderr: str | None,
    max_chars: int = 500,
) -> str:
    """Extract clean, actionable error detail from biliup stdout/stderr without head-truncation."""
    clean_out = _ANSI_ESCAPE_RE.sub("", stdout or "").strip()
    clean_err = _ANSI_ESCAPE_RE.sub("", stderr or "").strip()

    json_summary = ""
    for candidate in (clean_out, clean_err):
        if not candidate:
            continue
        try:
            parsed = parse_biliup_json_output(candidate)
        except ValueError:
            continue
        summary = _extract_json_error_summary(parsed)
        if summary:
            json_summary = summary
            break

    meaningful_lines: list[str] = []
    seen_lines: set[str] = set()
    for stream in (clean_err, clean_out):
        for raw_line in stream.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("{") and line.endswith("}"):
                continue
            if _ROUTINE_TRACING_RE.search(line) and not _ERROR_SIGNAL_RE.search(line):
                continue
            if line not in seen_lines:
                seen_lines.add(line)
                meaningful_lines.append(line)

    tail_lines = meaningful_lines[-5:]
    combined_parts: list[str] = []
    if json_summary:
        combined_parts.append(json_summary)
    for line in tail_lines:
        if not json_summary or line not in json_summary:
            combined_parts.append(line)

    if combined_parts:
        result = " | ".join(combined_parts)
    else:
        fallback = clean_err or clean_out or "unknown error"
        result = fallback[-max_chars:]

    if len(result) > max_chars:
        result = "…" + result[-(max_chars - 1) :]
    return result


def load_cookie_header(cookie_path: Path | str) -> tuple[str, str, str]:
    """Load Bilibili cookie JSON and return (cookie_header, bili_jct, dede_user_id).

    NEVER includes raw cookie values in any raised exception message.
    """
    resolved = Path(os.path.expanduser(str(cookie_path)))
    if not resolved.is_file():
        raise FileNotFoundError(f"Bilibili cookie file not found: {resolved}")

    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to read Bilibili cookie JSON at {resolved}") from exc

    cookies_list = None
    if isinstance(raw, dict):
        cookie_info = raw.get("cookie_info")
        if isinstance(cookie_info, dict) and isinstance(cookie_info.get("cookies"), list):
            cookies_list = cookie_info["cookies"]
        elif isinstance(raw.get("cookies"), list):
            cookies_list = raw["cookies"]

    if not cookies_list:
        raise ValueError(f"Invalid Bilibili cookie schema at {resolved}: missing cookie_info.cookies")

    pairs: list[str] = []
    bili_jct = ""
    dede_user_id = ""
    for item in cookies_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = str(item.get("value") or "").strip()
        if not name or not value:
            continue
        pairs.append(f"{name}={value}")
        if name == "bili_jct":
            bili_jct = value
        elif name == "DedeUserID":
            dede_user_id = value

    if not pairs:
        raise ValueError(f"No valid cookies found in {resolved}")

    return "; ".join(pairs), bili_jct, dede_user_id


def default_http_request(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Perform a standard-library HTTP request returning parsed JSON dict."""
    req_headers: dict[str, str] = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Referer": "https://member.bilibili.com/",
        "Accept": "application/json, text/plain, */*",
    }
    if headers:
        req_headers.update(headers)

    body: bytes | None = data
    if isinstance(body, str):
        body = body.encode("utf-8")
    elif isinstance(body, dict):
        body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

    req = urllib.request.Request(url=url, data=body, headers=req_headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        err_msg = f"HTTP {exc.code} requesting {url}"
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
            parsed_err = json.loads(err_body)
            if isinstance(parsed_err, dict) and parsed_err.get("message"):
                err_msg = f"{err_msg}: {parsed_err.get('message')}"
        except Exception:
            pass
        raise RuntimeError(err_msg) from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error requesting {url}: {exc.reason}") from None

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid JSON response from {url}") from exc

    if not isinstance(parsed, dict):
        raise RuntimeError(f"Unexpected non-dict JSON response from {url}")
    return parsed


def _default_cmd_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _normalize_topic(raw: dict[str, Any], source: str = "") -> dict[str, Any]:
    topic_id = int(raw.get("topic_id") or raw.get("id") or 0)
    name = str(raw.get("name") or raw.get("topic_name") or "").strip()
    mission_id = int(raw.get("mission_id") or 0)
    description = str(raw.get("description") or "").strip()
    item: dict[str, Any] = {
        "topic_id": topic_id,
        "name": name,
        "mission_id": mission_id,
        "description": description,
        "is_activity": bool(mission_id > 0),
    }
    if source:
        item["source"] = source
    elif raw.get("source"):
        item["source"] = str(raw["source"])
    return item


def fetch_candidate_topics(
    cookie_path: Path,
    tid: int = 231,
    keywords: list[str] | None = None,
    http_fn: HttpFn | None = None,
) -> list[dict[str, Any]]:
    """Fetch partition activity topics and keyword-searched topics from Bilibili."""
    cookie_header, _, _ = load_cookie_header(cookie_path)
    http = http_fn or default_http_request
    headers = {"Cookie": cookie_header}

    by_id: dict[int, dict[str, Any]] = {}
    ordered_keys: list[int] = []

    def _merge(raw_item: dict[str, Any], source: str) -> None:
        item = _normalize_topic(raw_item, source=source)
        if not item["name"]:
            return
        key = item["topic_id"] if item["topic_id"] > 0 else hash(item["name"])
        if key not in by_id:
            by_id[key] = item
            ordered_keys.append(key)
        else:
            existing = by_id[key]
            if item["mission_id"] > 0 and existing["mission_id"] <= 0:
                existing["mission_id"] = item["mission_id"]
                existing["is_activity"] = True
            if item["description"] and not existing["description"]:
                existing["description"] = item["description"]

    errors: list[str] = []

    # 1. Partition topics
    type_url = f"https://member.bilibili.com/x/vupre/web/topic/type?type_id={int(tid)}&pn=0&ps=30"
    try:
        resp = http(type_url, method="GET", headers=headers, timeout=15)
        topics = (resp.get("data") or {}).get("topics") or []
        for t in topics:
            if isinstance(t, dict):
                _merge(t, source="type")
    except Exception as exc:
        errors.append(f"topic/type: {exc}")

    # 2. Keyword search topics
    search_kws = keywords if keywords is not None else ["B站AI", "科技", "AI"]
    for kw in search_kws:
        kw_str = str(kw).strip()
        if not kw_str:
            continue
        search_url = (
            "https://member.bilibili.com/x/vupre/web/topic/search"
            f"?keywords={urllib.parse.quote(kw_str)}&pn=0&ps=20"
        )
        try:
            resp = http(search_url, method="GET", headers=headers, timeout=15)
            data = resp.get("data") or {}
            result = data.get("result") if isinstance(data.get("result"), dict) else {}
            topics = result.get("topics") or data.get("topics") or []
            for t in topics:
                if isinstance(t, dict):
                    _merge(t, source=f"search:{kw_str}")
        except Exception as exc:
            errors.append(f"topic/search({kw_str}): {exc}")

    if not ordered_keys and errors:
        raise RuntimeError("; ".join(errors))

    return [by_id[k] for k in ordered_keys]


def _extract_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in _TOKEN_RE.findall(text.lower()):
        if len(match) >= 2:
            tokens.add(match)
            # Also add 2-char bigrams for longer Chinese phrases to improve recall.
            if all("\u4e00" <= ch <= "\u9fff" for ch in match) and len(match) > 2:
                for i in range(len(match) - 1):
                    tokens.add(match[i : i + 2])
    return tokens


def score_topic(topic: dict[str, Any], content_text: str) -> float:
    """Score a candidate Bilibili topic for relevance, activity bonus, and noise penalty."""
    name = str(topic.get("name") or topic.get("topic_name") or "").strip()
    desc = str(topic.get("description") or "").strip()
    mission_id = int(topic.get("mission_id") or 0)

    topic_text = f"{name} {desc}".lower()
    content_lower = (content_text or "").lower()

    score = 0.0

    # Official incentivized activity boost
    if mission_id > 0:
        score += 10.0

    # Domain alignment rules
    for kw, weight in POSITIVE_DOMAIN_RULES:
        kw_l = kw.lower()
        if kw_l in topic_text:
            if not content_lower or kw_l in content_lower:
                score += weight
            else:
                score += weight * 0.5

    # Direct name match & token overlap with content
    if name and content_lower:
        if len(name) >= 2 and name.lower() in content_lower:
            score += 6.0
        content_tokens = _extract_tokens(content_lower)
        name_tokens = _extract_tokens(name)
        desc_tokens = _extract_tokens(desc)
        name_overlap = len(name_tokens & content_tokens)
        desc_overlap = len((desc_tokens - name_tokens) & content_tokens)
        score += min(name_overlap * 2.5, 12.5)
        score += min(desc_overlap * 1.0, 6.0)

    # Penalize off-topic / entertainment noise
    neg_hits = 0
    for neg in NEGATIVE_TOPIC_WORDS:
        if neg.lower() in topic_text:
            neg_hits += 1
    if neg_hits > 0:
        score -= 15.0
        if neg_hits > 1:
            score -= (neg_hits - 1) * 5.0

    return round(float(score), 2)


def rank_topics(
    candidates: list[dict[str, Any]],
    content_text: str,
    manual_topic: str | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Score and rank candidate topics, attaching score and is_activity fields."""
    ranked: list[dict[str, Any]] = []
    for raw in candidates:
        if not isinstance(raw, dict):
            continue
        item = _normalize_topic(raw)
        if not item["name"]:
            continue
        item["score"] = round(score_topic(item, content_text), 2)
        item["is_activity"] = bool(item["mission_id"] > 0)
        ranked.append(item)

    ranked.sort(key=lambda x: (-x["score"], -int(x["is_activity"]), x["topic_id"]))

    selected: dict[str, Any] | None = None
    manual_clean = (manual_topic or "").strip()
    if manual_clean:
        manual_lower = manual_clean.lower()
        for item in ranked:
            if item["name"].lower() == manual_lower:
                selected = item
                break
        if selected is None:
            for item in ranked:
                if manual_lower in item["name"].lower():
                    selected = item
                    break
        if selected is None:
            selected = {
                "topic_id": 0,
                "name": manual_clean,
                "mission_id": 0,
                "description": "",
                "score": round(score_topic({"name": manual_clean}, content_text), 2),
                "is_activity": False,
            }
            ranked.insert(0, selected)
    elif ranked:
        selected = ranked[0]

    return selected, ranked


def search_topics_online(
    cookie_path: Path,
    keyword: str,
    content_text: str = "",
    http_fn: HttpFn | None = None,
) -> list[dict[str, Any]]:
    """Search Bilibili topics online by keyword and return scored, sorted list."""
    kw = (keyword or "").strip()
    if not kw:
        return []

    cookie_header, _, _ = load_cookie_header(cookie_path)
    http = http_fn or default_http_request
    url = (
        "https://member.bilibili.com/x/vupre/web/topic/search"
        f"?keywords={urllib.parse.quote(kw)}&pn=0&ps=20"
    )
    resp = http(url, method="GET", headers={"Cookie": cookie_header}, timeout=15)
    data = resp.get("data") or {}
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    raw_topics = result.get("topics") or data.get("topics") or []

    candidates = [_normalize_topic(t, source=f"search:{kw}") for t in raw_topics if isinstance(t, dict)]
    _, ranked = rank_topics(candidates, content_text or kw)
    return ranked


def _parse_seasons_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    seasons_out: list[dict[str, Any]] = []
    episodes_out: list[dict[str, Any]] = []
    seen_bvids: set[str] = set()

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    raw_seasons = data.get("seasons") or data.get("list") or []
    if not isinstance(raw_seasons, list):
        return seasons_out, episodes_out

    for entry in raw_seasons:
        if not isinstance(entry, dict):
            continue
        season_obj = entry.get("season") if isinstance(entry.get("season"), dict) else entry
        season_id = int(season_obj.get("id") or season_obj.get("season_id") or 0)
        season_title = str(season_obj.get("title") or season_obj.get("season_title") or "").strip()
        season_ep_count = int(season_obj.get("ep_count") or entry.get("ep_count") or 0)

        sections_raw = entry.get("sections")
        if isinstance(sections_raw, dict):
            sections_list = sections_raw.get("sections") or []
        elif isinstance(sections_raw, list):
            sections_list = sections_raw
        else:
            sections_list = []

        if sections_list:
            for sec in sections_list:
                if not isinstance(sec, dict):
                    continue
                sec_id = int(sec.get("id") or sec.get("section_id") or 0)
                sec_title = str(sec.get("title") or sec.get("section_title") or "正片").strip()
                ep_count = int(sec.get("ep_count") if sec.get("ep_count") is not None else season_ep_count)
                seasons_out.append(
                    {
                        "season_id": season_id,
                        "season_title": season_title,
                        "section_id": sec_id,
                        "section_title": sec_title,
                        "ep_count": ep_count,
                    }
                )
        elif season_id > 0:
            seasons_out.append(
                {
                    "season_id": season_id,
                    "season_title": season_title,
                    "section_id": int(entry.get("section_id") or 0),
                    "section_title": str(entry.get("section_title") or "正片").strip(),
                    "ep_count": season_ep_count,
                }
            )

        part_eps = entry.get("part_episodes") or []
        if isinstance(part_eps, list):
            for ep in part_eps:
                if not isinstance(ep, dict):
                    continue
                bvid = str(ep.get("bvid") or "").strip()
                cid = int(ep.get("cid") or 0)
                aid = int(ep.get("aid") or 0)
                if bvid and bvid not in seen_bvids:
                    seen_bvids.add(bvid)
                    episodes_out.append({"bvid": bvid, "cid": cid, "aid": aid})

    return seasons_out, episodes_out


def fetch_account_seasons(
    cookie_path: Path,
    http_fn: HttpFn | None = None,
    cmd_runner: CmdRunner | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch account seasons & sample episodes via Bilibili web API with biliup CLI fallback."""
    http = http_fn or default_http_request
    runner = cmd_runner or _default_cmd_runner

    http_err: Exception | None = None
    try:
        cookie_header, _, _ = load_cookie_header(cookie_path)
        url = "https://member.bilibili.com/x2/creative/web/seasons?pn=1&ps=50"
        resp = http(url, method="GET", headers={"Cookie": cookie_header}, timeout=15)
        if int(resp.get("code", 0)) != 0:
            raise RuntimeError(f"seasons API returned code={resp.get('code')}: {resp.get('message')}")
        return _parse_seasons_payload(resp)
    except Exception as exc:
        http_err = exc

    # Fallback: biliup season list --json
    cmd = [
        resolve_biliup_bin(),
        "-u",
        str(Path(os.path.expanduser(str(cookie_path)))),
        "--quiet",
        "season",
        "list",
        "--json",
    ]
    proc = runner(cmd)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Failed to fetch seasons via HTTP ({http_err}) and biliup fallback (rc={proc.returncode})"
        )
    parsed = parse_biliup_json_output(proc.stdout)
    return _parse_seasons_payload(parsed)


def check_guide_card_preflight(
    cookie_path: Path,
    profile: dict[str, Any],
    sample_episodes: list[dict[str, Any]] | None = None,
    http_fn: HttpFn | None = None,
) -> dict[str, Any]:
    """Verify guide_attention card status on latest sample episode."""
    auto_create = bool(profile.get("auto_create_guide_card", True))
    sample = None
    for ep in sample_episodes or []:
        if isinstance(ep, dict) and ep.get("bvid") and ep.get("cid"):
            sample = ep
            break

    if sample is None:
        status_text = (
            "账号已配置新投稿自动添加互动引导卡 (auto_create=true)，暂无合集样本稿件可实时抽检"
            if auto_create
            else "未开启新投稿自动添加互动引导卡"
        )
        return {
            "auto_create": auto_create,
            "verified_live": False,
            "sample_bvid": None,
            "guide_attention": [],
            "status_text": status_text,
        }

    bvid = str(sample["bvid"])
    cid = int(sample["cid"])
    cookie_header, _, _ = load_cookie_header(cookie_path)
    http = http_fn or default_http_request
    url = f"https://api.bilibili.com/x/player/wbi/v2?bvid={urllib.parse.quote(bvid)}&cid={cid}"
    resp = http(url, method="GET", headers={"Cookie": cookie_header}, timeout=15)
    guide_attention = (resp.get("data") or {}).get("guide_attention") or []
    if not isinstance(guide_attention, list):
        guide_attention = []
    verified_live = len(guide_attention) > 0

    if verified_live:
        status_text = (
            f"已实时核验样本稿件 {bvid} 含 {len(guide_attention)} 个互动引导卡 "
            f"(auto_create={'true' if auto_create else 'false'})"
        )
    elif auto_create:
        status_text = f"账号已配置 auto_create=true（样本稿件 {bvid} 未检出 guide_attention）"
    else:
        status_text = f"未开启自动添加互动引导卡（样本稿件 {bvid} 无 guide_attention）"

    return {
        "auto_create": auto_create,
        "verified_live": verified_live,
        "sample_bvid": bvid,
        "guide_attention": guide_attention,
        "status_text": status_text,
    }


def _build_content_text(meta: dict[str, Any]) -> str:
    parts: list[str] = []
    if meta.get("title"):
        parts.append(str(meta["title"]))
    for t in meta.get("titles_raw") or []:
        parts.append(str(t))
    for tag in meta.get("custom_tags") or []:
        parts.append(str(tag))
    if meta.get("desc"):
        parts.append(str(meta["desc"]))
    return "\n".join(p for p in parts if p)


def fetch_preflight_bundle(
    cookie_path: Path,
    profile: dict[str, Any],
    meta: dict[str, Any],
    manual_topic: str | None = None,
    offline: bool = False,
    http_fn: HttpFn | None = None,
    cmd_runner: CmdRunner | None = None,
) -> dict[str, Any]:
    """Fetch complete read-only preflight bundle without crashing on network/cookie errors."""
    content_text = _build_content_text(meta or {})
    auto_create = bool(profile.get("auto_create_guide_card", True))

    if offline:
        selected_topic, ranked_topics = rank_topics([], content_text, manual_topic=manual_topic)
        return {
            "online": False,
            "selected_topic": selected_topic,
            "candidate_topics": ranked_topics,
            "seasons": [],
            "guide_card": {
                "auto_create": auto_create,
                "verified_live": False,
                "sample_bvid": None,
                "guide_attention": [],
                "status_text": (
                    "离线模式：默认按账号配置 auto_create=true 处理"
                    if auto_create
                    else "离线模式：未开启自动添加互动引导卡"
                ),
            },
            "errors": [],
        }

    errors: list[str] = []
    selected_topic: dict[str, Any] | None = None
    candidate_topics: list[dict[str, Any]] = []
    seasons: list[dict[str, Any]] = []
    sample_episodes: list[dict[str, Any]] = []
    guide_card: dict[str, Any] = {
        "auto_create": auto_create,
        "verified_live": False,
        "sample_bvid": None,
        "guide_attention": [],
        "status_text": "未能完成互动引导卡在线核验",
    }

    tid = int(profile.get("tid", 231))
    keywords = profile.get("topic_search_keywords") or ["B站AI", "科技", "AI"]

    try:
        raw_topics = fetch_candidate_topics(cookie_path, tid=tid, keywords=keywords, http_fn=http_fn)
        selected_topic, candidate_topics = rank_topics(raw_topics, content_text, manual_topic=manual_topic)
    except Exception as exc:
        errors.append(f"拉取活动话题失败: {exc}")
        selected_topic, candidate_topics = rank_topics([], content_text, manual_topic=manual_topic)

    try:
        seasons, sample_episodes = fetch_account_seasons(
            cookie_path, http_fn=http_fn, cmd_runner=cmd_runner
        )
    except Exception as exc:
        errors.append(f"拉取账号合集失败: {exc}")

    try:
        guide_card = check_guide_card_preflight(
            cookie_path, profile, sample_episodes=sample_episodes, http_fn=http_fn
        )
    except Exception as exc:
        errors.append(f"核验互动引导卡失败: {exc}")

    online = bool(candidate_topics or seasons or guide_card.get("verified_live"))
    return {
        "online": online,
        "selected_topic": selected_topic,
        "candidate_topics": candidate_topics,
        "seasons": seasons,
        "guide_card": guide_card,
        "errors": errors,
    }


def upload_cover_4x3(
    cookie_path: Path,
    cover_4x3_path: Path,
    cmd_runner: CmdRunner | None = None,
) -> str:
    """Upload 4:3 cover image via biliup and return the BFS cover URL."""
    runner = cmd_runner or _default_cmd_runner
    cmd = [
        resolve_biliup_bin(),
        "-u",
        str(Path(os.path.expanduser(str(cookie_path)))),
        "--quiet",
        "video",
        "upload-cover",
        str(cover_4x3_path),
        "--json",
    ]
    proc = runner(cmd)
    if proc.returncode != 0:
        err_detail = format_biliup_error(proc.stdout, proc.stderr)
        raise RuntimeError(f"biliup video upload-cover failed (rc={proc.returncode}): {err_detail}")

    parsed = parse_biliup_json_output(proc.stdout)
    data = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
    cover_url = str(data.get("cover_url") or data.get("url") or "").strip()
    if not cover_url:
        raise ValueError("biliup upload-cover response missing data.cover_url")
    return cover_url


def build_biliup_upload_command(
    cookie_path: Path,
    video_path: Path,
    cover_16x9_path: Path,
    cover43_url: str,
    submission: dict[str, Any],
    profile: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    """Build top-level `biliup upload --submit web` CLI command and extra_fields payload.

    NEVER uses `biliup video precheck` or `biliup video publish` so `--dtime`
    supports Bilibili's full >=5m ~ <=15d scheduling window.
    """
    submit_mode = str(submission.get("submit") or profile.get("submit") or "web")
    line = str(submission.get("line") or profile.get("line") or "bda2")
    limit = int(submission["limit"]) if submission.get("limit") is not None else int(profile.get("limit", 2))
    title = str(submission.get("title") or "").strip()
    desc = str(submission.get("desc") or "")
    dynamic = str(submission.get("dynamic") or "")

    raw_tags = submission.get("tags")
    if isinstance(raw_tags, str):
        tag_csv = raw_tags
    elif isinstance(raw_tags, list):
        tag_csv = ",".join(str(t).strip() for t in raw_tags if str(t).strip())
    else:
        tag_csv = ""

    tid = int(submission["tid"]) if submission.get("tid") is not None else int(profile.get("tid", 231))
    copyright_val = (
        int(submission["copyright"])
        if submission.get("copyright") is not None
        else int(profile.get("copyright", 1))
    )
    no_reprint = (
        int(submission["no_reprint"])
        if submission.get("no_reprint") is not None
        else int(profile.get("no_reprint", 1))
    )
    dolby = int(submission["dolby"]) if submission.get("dolby") is not None else int(profile.get("dolby", 1))
    hires = int(submission["hires"]) if submission.get("hires") is not None else int(profile.get("hires", 1))

    extra_fields: dict[str, Any] = {}
    if cover43_url:
        extra_fields["cover43"] = cover43_url

    human_type2 = (
        submission["human_type2"]
        if submission.get("human_type2") is not None
        else profile.get("human_type2")
    )
    if human_type2 is not None and int(human_type2) > 0:
        extra_fields["human_type2"] = int(human_type2)

    ai_declaration_enabled = bool(submission.get("ai_declaration_enabled", True))
    if ai_declaration_enabled:
        cs_id_raw = (
            submission["creation_statement_id"]
            if submission.get("creation_statement_id") is not None
            else profile.get("creation_statement_id", 1)
        )
        if cs_id_raw is not None and int(cs_id_raw) > 0:
            extra_fields["creation_statement"] = {"id": int(cs_id_raw)}
        else:
            neutral_mark = str(submission.get("neutral_mark") or profile.get("neutral_mark") or "").strip()
            if neutral_mark:
                extra_fields["neutral_mark"] = neutral_mark

    selected_topic = submission.get("selected_topic")
    topic_id = submission.get("topic_id")
    mission_id = submission.get("mission_id")
    if isinstance(selected_topic, dict):
        if topic_id is None:
            topic_id = selected_topic.get("topic_id")
        if mission_id is None:
            mission_id = selected_topic.get("mission_id")

    if topic_id is not None and int(topic_id) > 0:
        extra_fields["topic_id"] = int(topic_id)

    adorder_enabled = bool(submission.get("adorder_enabled", False))
    if adorder_enabled:
        adorder_id = submission.get("adorder_id") or profile.get("adorder_id")
        adorder_type = (
            submission["adorder_type"]
            if submission.get("adorder_type") is not None
            else profile.get("adorder_type", 2)
        )
        if adorder_id is not None and int(adorder_id) > 0:
            extra_fields["adorder_id"] = int(adorder_id)
            extra_fields["adorder_type"] = int(adorder_type)

    cmd: list[str] = [
        resolve_biliup_bin(),
        "-u",
        str(Path(os.path.expanduser(str(cookie_path)))),
        "upload",
        str(video_path),
        "--submit",
        submit_mode,
        "--line",
        line,
        "--limit",
        str(limit),
        "--cover",
        str(cover_16x9_path),
        "--title",
        title,
        "--desc",
        desc,
        "--dynamic",
        dynamic,
        "--tag",
        tag_csv,
        "--tid",
        str(tid),
        "--copyright",
        str(copyright_val),
        "--no-reprint",
        str(no_reprint),
        "--dolby",
        str(dolby),
        "--hires",
        str(hires),
        "--extra-fields",
        json.dumps(extra_fields, ensure_ascii=False),
    ]

    if mission_id is not None and int(mission_id) > 0:
        cmd.extend(["--mission-id", str(int(mission_id))])

    dtime = submission.get("dtime")
    if dtime is not None and int(dtime) > 0:
        cmd.extend(["--dtime", str(int(dtime))])

    cmd.extend(["--yes", "--no-interactive", "--json"])
    return cmd, extra_fields


def add_to_season(
    cookie_path: Path,
    section_id: int,
    aid: int,
    cid: int,
    title: str,
    http_fn: HttpFn | None = None,
) -> dict[str, Any]:
    """Add an uploaded (including unpublic/scheduled) archive directly to a season section."""
    cookie_header, bili_jct, _ = load_cookie_header(cookie_path)
    if not bili_jct:
        raise ValueError("Cookie missing bili_jct required for season episode addition")

    http = http_fn or default_http_request
    url = (
        "https://member.bilibili.com/x2/creative/web/season/section/episodes/add"
        f"?csrf={urllib.parse.quote(bili_jct)}"
    )
    payload = {
        "sectionId": int(section_id),
        "episodes": [
            {
                "title": str(title),
                "aid": int(aid),
                "cid": int(cid),
                "charging_pay": 0,
            }
        ],
    }
    headers = {
        "Cookie": cookie_header,
        "Content-Type": "application/json; charset=utf-8",
        "Origin": "https://member.bilibili.com",
        "Referer": "https://member.bilibili.com/",
    }
    resp = http(
        url,
        method="POST",
        headers=headers,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        timeout=15,
    )
    if int(resp.get("code", 0)) != 0:
        raise RuntimeError(
            f"add_to_season failed (code={resp.get('code')}): {resp.get('message', 'unknown error')}"
        )
    return resp


def verify_submission(
    cookie_path: Path,
    bvid: str,
    expected: dict[str, Any] | None = None,
    retries: int = 3,
    retry_delay: float = 2.0,
    http_fn: HttpFn | None = None,
) -> dict[str, Any]:
    """Read back submitted archive via archive/view and player/wbi/v2 for verification."""
    cookie_header, _, _ = load_cookie_header(cookie_path)
    http = http_fn or default_http_request
    headers = {"Cookie": cookie_header}
    expected = expected or {}

    view_url = f"https://member.bilibili.com/x/vupre/web/archive/view?bvid={urllib.parse.quote(bvid)}"
    last_err: Exception | None = None
    view_resp: dict[str, Any] | None = None
    attempts = max(1, int(retries))

    for attempt in range(attempts):
        try:
            resp = http(view_url, method="GET", headers=headers, timeout=15)
            if int(resp.get("code", 0)) == 0 and isinstance(resp.get("data"), dict):
                view_resp = resp
                break
            last_err = RuntimeError(
                f"archive/view returned code={resp.get('code')}: {resp.get('message')}"
            )
        except Exception as exc:
            last_err = exc
        if attempt + 1 < attempts and retry_delay > 0:
            time.sleep(retry_delay)

    if view_resp is None:
        raise RuntimeError(f"Failed to read back archive {bvid}: {last_err}")

    data = view_resp.get("data") or {}
    archive = data.get("archive") if isinstance(data.get("archive"), dict) else {}
    videos = data.get("videos") if isinstance(data.get("videos"), list) else []

    aid = int(archive["aid"]) if archive.get("aid") else None
    cid: int | None = None
    if videos and isinstance(videos[0], dict) and videos[0].get("cid"):
        cid = int(videos[0]["cid"])
    elif archive.get("cid"):
        cid = int(archive["cid"])

    act_season_id = int(archive.get("season_id") or 0)
    in_season = bool(data.get("in_season") or act_season_id > 0)

    guide_attention: list[Any] = []
    if cid:
        try:
            wbi_url = (
                "https://api.bilibili.com/x/player/wbi/v2"
                f"?bvid={urllib.parse.quote(bvid)}&cid={cid}"
            )
            wbi_resp = http(wbi_url, method="GET", headers=headers, timeout=15)
            ga = (wbi_resp.get("data") or {}).get("guide_attention")
            if isinstance(ga, list):
                guide_attention = ga
        except Exception:
            guide_attention = []

    checks: list[dict[str, Any]] = []

    def _add_check(key: str, label: str, exp_val: Any, act_val: Any, status: str) -> None:
        checks.append(
            {
                "key": key,
                "label": label,
                "expected": exp_val,
                "actual": act_val,
                "status": status,
            }
        )

    # Title check
    if expected.get("title"):
        act_title = str(archive.get("title") or "")
        _add_check(
            "title",
            "稿件标题",
            expected["title"],
            act_title,
            "pass" if act_title == str(expected["title"]) else "warn",
        )

    # 16:9 cover check
    act_cover = str(archive.get("cover") or "")
    _add_check("cover_16x9", "16:9 主封面", "已上传", act_cover or "未返回", "pass" if act_cover else "fail")

    # 4:3 cover check
    if expected.get("cover43_url") or expected.get("cover43"):
        act_cover43 = str(archive.get("cover43") or "")
        _add_check(
            "cover_4x3",
            "4:3 竖版/推荐封面",
            "已上传",
            act_cover43 or "未返回",
            "pass" if act_cover43 else "warn",
        )

    # Partition tid check
    if expected.get("tid") is not None:
        act_tid = archive.get("tid")
        _add_check(
            "tid",
            "分区 tid",
            int(expected["tid"]),
            act_tid,
            "pass" if act_tid == int(expected["tid"]) else "fail",
        )

    # Secondary partition human_type2 check
    if expected.get("human_type2"):
        exp_ht2 = int(expected["human_type2"])
        raw_ht2 = archive.get("human_type2")
        if isinstance(raw_ht2, dict):
            act_ht2_id = int(raw_ht2.get("id") or 0)
            act_ht2_name = str(raw_ht2.get("name") or "").strip()
            act_ht2_disp: Any = f"{act_ht2_id} ({act_ht2_name})" if act_ht2_name else act_ht2_id
        else:
            act_ht2_id = int(raw_ht2 or 0)
            act_ht2_disp = act_ht2_id or "未设置"
        _add_check(
            "human_type2",
            "二级分区 human_type2",
            exp_ht2,
            act_ht2_disp,
            "pass" if act_ht2_id == exp_ht2 else "warn",
        )

    # Tags check
    if expected.get("tags"):
        exp_tags = [str(t).strip() for t in expected["tags"] if str(t).strip()]
        act_tag_str = str(archive.get("tag") or "")
        act_tags = [t.strip() for t in act_tag_str.split(",") if t.strip()]
        missing = [t for t in exp_tags if t.lower() not in {a.lower() for a in act_tags}]
        _add_check(
            "tags",
            "标签 (1+9)",
            f"{len(exp_tags)} 个标签",
            f"{len(act_tags)} 个标签" + (f"（缺失: {', '.join(missing)}）" if missing else ""),
            "pass" if not missing else "warn",
        )

    # Topic / activity check
    if expected.get("topic_id"):
        act_topic_id = archive.get("topic_id")
        _add_check(
            "topic_id",
            "活动/话题绑定",
            int(expected["topic_id"]),
            act_topic_id,
            "pass" if act_topic_id == int(expected["topic_id"]) else "warn",
        )

    # Mission ID check
    if expected.get("mission_id"):
        exp_mid = int(expected["mission_id"])
        act_mid = int(archive.get("mission_id") or 0)
        _add_check(
            "mission_id",
            "活动任务 mission_id",
            exp_mid,
            act_mid or "未绑定",
            "pass" if act_mid == exp_mid else "warn",
        )

    # AI declaration / creation statement check
    if expected.get("ai_declaration_enabled"):
        cs = archive.get("creation_statement")
        cs_id = int(cs.get("id") or 0) if isinstance(cs, dict) else 0
        cs_content = str(cs.get("content") or "").strip() if isinstance(cs, dict) else ""
        act_ai_mark = cs_content or str(archive.get("neutral_mark") or "").strip()
        act_disp = f"{act_ai_mark} (id={cs_id})" if (act_ai_mark and cs_id) else (act_ai_mark or "未检出")
        if expected.get("creation_statement_id") is not None:
            exp_cs_id = int(expected["creation_statement_id"])
            exp_disp = f"含AI生成内容 (id={exp_cs_id})" if exp_cs_id == 1 else f"id={exp_cs_id}"
            ai_ok = (cs_id == exp_cs_id) or (
                cs_id == 0 and exp_cs_id == 1 and act_ai_mark == "含AI生成内容"
            )
        else:
            exp_disp = "已开启"
            ai_ok = bool(act_ai_mark)
        _add_check(
            "ai_declaration",
            "创作声明",
            exp_disp,
            act_disp,
            "pass" if ai_ok else "warn",
        )

    # Audio quality (Dolby / Hi-Res) check
    if expected.get("dolby") or expected.get("hires"):
        attrs = archive.get("attrs") if isinstance(archive.get("attrs"), dict) else archive
        act_dolby = bool(attrs.get("is_dolby") or archive.get("is_dolby") or archive.get("dolby"))
        act_hires = bool(
            attrs.get("lossless_music") or archive.get("lossless_music") or archive.get("hires")
        )
        exp_parts: list[str] = []
        act_parts: list[str] = []
        audio_ok = True
        if expected.get("dolby"):
            exp_parts.append("杜比")
            if act_dolby:
                act_parts.append("杜比✓")
            else:
                act_parts.append("杜比✗")
                audio_ok = False
        if expected.get("hires"):
            exp_parts.append("Hi-Res")
            if act_hires:
                act_parts.append("Hi-Res✓")
            else:
                act_parts.append("Hi-Res✗")
                audio_ok = False
        _add_check(
            "audio_quality",
            "音质增强",
            " + ".join(exp_parts),
            " / ".join(act_parts),
            "pass" if audio_ok else "warn",
        )

    # Adorder check
    if expected.get("adorder_enabled"):
        exp_ad_id = int(expected.get("adorder_id") or 0)
        act_ad_id = int(archive.get("adorder_id") or 0)
        act_ad_name = str(archive.get("adorder_name") or "").strip()
        ad_ok = (exp_ad_id > 0 and act_ad_id == exp_ad_id) or bool(act_ad_name)
        _add_check(
            "adorder",
            "视频带货",
            exp_ad_id or "已开启",
            act_ad_name or (str(act_ad_id) if act_ad_id else "未检出"),
            "pass" if ad_ok else "warn",
        )

    # Season check
    if expected.get("season_enabled"):
        exp_season_id = int(expected.get("season_id") or 0)
        season_ok = (
            act_season_id > 0 and (exp_season_id == 0 or act_season_id == exp_season_id)
        ) or in_season
        _add_check(
            "season",
            "合集归属",
            exp_season_id or "已入合集",
            f"已入合集 (season_id={act_season_id or exp_season_id})" if season_ok else "未入合集",
            "pass" if season_ok else "fail",
        )

    # Schedule dtime check
    if expected.get("dtime"):
        act_dtime = int(archive.get("dtime") or 0)
        _add_check(
            "dtime",
            "定时发布时间戳",
            int(expected["dtime"]),
            act_dtime or "未设置",
            "pass" if act_dtime == int(expected["dtime"]) else "warn",
        )

    # Guide card auto_create check
    archive_state = int(archive.get("state") if archive.get("state") is not None else -1)
    if guide_attention:
        _add_check(
            "guide_card_auto_create",
            "互动引导卡 (auto_create)",
            "自动挂载",
            f"已生效 ({len(guide_attention)} 项)",
            "pass",
        )
    elif archive_state != 0:
        _add_check(
            "guide_card_auto_create",
            "互动引导卡 (auto_create)",
            "自动挂载 (auto_create=true)",
            f"待生效（稿件当前 state={archive_state} 尚未公开，公开后由B站服务端自动挂载）",
            "pending",
        )
    else:
        _add_check(
            "guide_card_auto_create",
            "互动引导卡 (auto_create)",
            "自动挂载 (auto_create=true)",
            "未检出 guide_attention",
            "warn",
        )

    all_passed = all(c["status"] in ("pass", "pending") for c in checks)

    return {
        "bvid": bvid,
        "aid": aid,
        "cid": cid,
        "in_season": in_season,
        "archive": archive,
        "guide_attention": guide_attention,
        "checks": checks,
        "all_passed": all_passed,
    }


def _extract_upload_ids(parsed: dict[str, Any]) -> tuple[str, int | None, int | None]:
    candidates: list[dict[str, Any]] = []
    data = parsed.get("data")
    if isinstance(data, dict):
        candidates.append(data)
        if isinstance(data.get("result"), dict):
            candidates.append(data["result"])
        results = data.get("results")
        if isinstance(results, list) and results and isinstance(results[0], dict):
            candidates.append(results[0])
    candidates.append(parsed)

    bvid = ""
    aid: int | None = None
    cid: int | None = None
    for obj in candidates:
        if not bvid and obj.get("bvid"):
            bvid = str(obj["bvid"]).strip()
        if aid is None and obj.get("aid"):
            aid = int(obj["aid"])
        if cid is None and obj.get("cid"):
            cid = int(obj["cid"])
    return bvid, aid, cid


def lookup_recent_archive_by_title(
    cookie_path: Path,
    title: str,
    min_ctime: int,
    retries: int = 3,
    retry_delay: float = 1.5,
    http_fn: HttpFn | None = None,
) -> tuple[str, int | None]:
    """Look up a newly submitted archive's (bvid, aid) via Creator Center recent archives API."""
    cookie_header, _, _ = load_cookie_header(cookie_path)
    http = http_fn or default_http_request
    headers = {"Cookie": cookie_header}
    url = "https://member.bilibili.com/x/web/archives?status=is_pubing,pubed,not_pubed&pn=1&ps=10"
    target_title = (title or "").strip()
    attempts = max(1, int(retries))
    delay = 0.0 if http_fn is not None else retry_delay

    for attempt in range(attempts):
        try:
            resp = http(url, method="GET", headers=headers, timeout=15)
            arc_audits = (resp.get("data") or {}).get("arc_audits") or []
            if isinstance(arc_audits, list):
                # Pass 1: exact title match within [min_ctime - 180, +inf)
                for item in arc_audits:
                    if not isinstance(item, dict):
                        continue
                    arc = item.get("Archive") or item.get("archive") or {}
                    if not isinstance(arc, dict):
                        continue
                    arc_bvid = str(arc.get("bvid") or "").strip()
                    arc_title = str(arc.get("title") or "").strip()
                    arc_ctime = int(arc.get("ctime") or 0)
                    if arc_bvid and arc_title == target_title and arc_ctime >= min_ctime - 180:
                        arc_aid = int(arc["aid"]) if arc.get("aid") else None
                        return arc_bvid, arc_aid

                # Pass 2: fallback to newest archive with ctime >= min_ctime - 60
                newest: tuple[int, str, int | None] | None = None
                for item in arc_audits:
                    if not isinstance(item, dict):
                        continue
                    arc = item.get("Archive") or item.get("archive") or {}
                    if not isinstance(arc, dict):
                        continue
                    arc_bvid = str(arc.get("bvid") or "").strip()
                    arc_ctime = int(arc.get("ctime") or 0)
                    if arc_bvid and arc_ctime >= min_ctime - 60:
                        arc_aid = int(arc["aid"]) if arc.get("aid") else None
                        if newest is None or arc_ctime > newest[0]:
                            newest = (arc_ctime, arc_bvid, arc_aid)
                if newest is not None:
                    return newest[1], newest[2]
        except Exception:
            pass

        if attempt + 1 < attempts and delay > 0:
            time.sleep(delay)

    return "", None


def execute_publish_pipeline(
    pack_dir: Path,
    submission: dict[str, Any],
    profile: dict[str, Any],
    cookie_path: Path | None = None,
    on_event: EventCallback | None = None,
    http_fn: HttpFn | None = None,
    cmd_runner: CmdRunner | None = None,
) -> dict[str, Any]:
    """Execute the full 4-step Bilibili publish & verification pipeline."""
    pack_path = Path(pack_dir)
    force = bool(submission.get("force", False))

    # 1. Duplicate receipt guard
    existing_receipt = core.load_receipt(pack_path)
    if existing_receipt is not None and not force:
        prev_bvid = existing_receipt.get("bvid") or "unknown"
        raise FileExistsError(
            f"素材包已存在发布回执 ({core.RECEIPT_FILENAME}, bvid={prev_bvid})，为防止重复投稿已拦截；如需重投请设置 force=True"
        )

    # 2. Schedule validation (>=5m and <=15d, no legacy 4h block)
    schedule_mode = submission.get("schedule_mode")
    raw_dtime = submission.get("dtime")
    raw_schedule_at = submission.get("schedule_at")
    dtime: int | None = None
    if schedule_mode == "scheduled" or raw_dtime is not None or raw_schedule_at:
        sched_input = raw_dtime if raw_dtime is not None else raw_schedule_at
        sched = core.validate_schedule_time(sched_input)
        if not sched["valid"]:
            raise ValueError(sched["error"] or "定时发布时间不符合要求（需 ≥5 分钟且 ≤15 天）")
        dtime = sched["dtime"]

    # 3. Adorder + schedule double-confirmation guard
    adorder_enabled = bool(submission.get("adorder_enabled", False))
    adorder_confirmed = bool(submission.get("adorder_schedule_confirmed", False))
    guard = core.check_adorder_schedule_guard(adorder_enabled, dtime, confirmed=adorder_confirmed)
    if guard["requires_double_confirm"] and not guard["confirmed"]:
        raise ValueError(
            guard["warning"] or "视频带货与定时发布同时开启会触发B站定时锁死，必须先完成二次确认"
        )

    # 4. Validate submission metadata (title, tags, desc)
    title = str(submission.get("title") or "").strip()
    desc = str(submission.get("desc") or "")
    dynamic = str(submission.get("dynamic") or "")
    if submission.get("tags") is not None:
        tags = [str(t).strip() for t in submission["tags"] if str(t).strip()]
    else:
        tags = core.compose_tags(submission.get("selected_topic"), submission.get("custom_tags") or [])

    meta_errors = core.validate_submission_meta(title, tags, desc, dynamic)
    if meta_errors:
        raise ValueError("; ".join(meta_errors))

    # 5. Resolve assets & cookie path
    assets = core.find_assets(pack_path)
    video_path = Path(submission["video_path"]) if submission.get("video_path") else assets["video"]
    cover_16x9_path = (
        Path(submission["cover_16x9_path"]) if submission.get("cover_16x9_path") else assets["cover_16x9"]
    )
    cover_4x3_path = (
        Path(submission["cover_4x3_path"]) if submission.get("cover_4x3_path") else assets["cover_4x3"]
    )
    resolved_cookie = Path(
        os.path.expanduser(str(cookie_path or profile.get("cookie_path") or "~/.bilibili/cookies.json"))
    )

    effective_submission = dict(submission)
    effective_submission.update(
        {
            "title": title,
            "tags": tags,
            "desc": desc,
            "dynamic": dynamic,
            "dtime": dtime,
        }
    )

    runner = cmd_runner or _default_cmd_runner
    step_records: list[dict[str, Any]] = []

    def _emit(event: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(event)

    def _emit_step(step: int, key: str, status: str, message: str, data: dict[str, Any] | None = None) -> None:
        payload = {
            "event": "step",
            "step": step,
            "key": key,
            "status": status,
            "message": message,
            "data": data or {},
        }
        if status in ("done", "skipped", "error"):
            step_records.append(payload)
        _emit(payload)

    current_step = 1
    current_key = "upload_cover_43"

    try:
        # Step 1: Upload 4:3 cover
        _emit_step(1, "upload_cover_43", "running", "正在上传 4:3 封面...")
        cover43_url = upload_cover_4x3(resolved_cookie, cover_4x3_path, cmd_runner=runner)
        _emit_step(1, "upload_cover_43", "done", "4:3 封面上传完成", {"cover43_url": cover43_url})

        # Step 2: Upload video & submit archive via top-level `biliup upload --submit web`
        current_step = 2
        current_key = "submit_archive"
        _emit_step(2, "submit_archive", "running", "正在上传视频并提交投稿...")
        cmd, extra_fields = build_biliup_upload_command(
            resolved_cookie,
            video_path,
            cover_16x9_path,
            cover43_url,
            effective_submission,
            profile,
        )
        submit_started_ts = int(time.time())
        proc = runner(cmd)
        if proc.returncode != 0:
            err_detail = format_biliup_error(proc.stdout, proc.stderr)
            raise RuntimeError(f"biliup upload failed (rc={proc.returncode}): {err_detail}")

        # Tier 1: JSON envelope
        bvid = ""
        aid: int | None = None
        cid: int | None = None
        upload_resp: dict[str, Any] | None = None
        try:
            upload_resp = parse_biliup_json_output(proc.stdout)
        except ValueError:
            upload_resp = None

        if isinstance(upload_resp, dict):
            if upload_resp.get("success") is False:
                err_msg = (
                    _extract_json_error_summary(upload_resp)
                    or format_biliup_error(proc.stdout, proc.stderr)
                    or "biliup upload reported success=false"
                )
                raise RuntimeError(f"biliup upload failed: {err_msg}")
            bvid, aid, cid = _extract_upload_ids(upload_resp)

        # Tier 2: Stdout + Stderr regex scan for BV id & aid
        if not bvid:
            combined_output = f"{proc.stdout or ''}\n{proc.stderr or ''}"
            bv_matches = re.findall(r"\b(BV[0-9A-Za-z]{10})\b", combined_output)
            if bv_matches:
                bvid = bv_matches[-1]
            if aid is None:
                aid_matches = re.findall(r'"?aid"?\s*[:=]\s*(\d+)', combined_output)
                if aid_matches:
                    aid = int(aid_matches[-1])

        # Tier 3: Creator Center recent archives API fallback
        if not bvid:
            bvid, fallback_aid = lookup_recent_archive_by_title(
                resolved_cookie,
                title,
                min_ctime=submit_started_ts,
                retries=3,
                retry_delay=0.0 if http_fn else 1.5,
                http_fn=http_fn,
            )
            if aid is None and fallback_aid is not None:
                aid = fallback_aid

        if not bvid:
            raise RuntimeError("biliup upload succeeded but response did not contain bvid")
        _emit_step(
            2,
            "submit_archive",
            "done",
            f"视频投稿成功：{bvid}",
            {"bvid": bvid, "aid": aid, "cid": cid},
        )

        # Step 3: Add directly to season section (supports unpublic/scheduled archives)
        current_step = 3
        current_key = "add_season"
        season_enabled = bool(effective_submission.get("season_enabled", True))
        season_id = (
            effective_submission["season_id"]
            if effective_submission.get("season_id") is not None
            else profile.get("season_id")
        )
        section_id = (
            effective_submission["section_id"]
            if effective_submission.get("section_id") is not None
            else profile.get("section_id")
        )

        season_added = False
        if season_enabled and section_id is not None and int(section_id) > 0:
            _emit_step(
                3,
                "add_season",
                "running",
                f"正在加入合集 (section_id={int(section_id)})...",
                {"season_id": int(season_id or 0), "section_id": int(section_id)},
            )
            if not aid or not cid:
                # Look up aid/cid from archive/view before adding to season.
                pre_view = verify_submission(
                    resolved_cookie,
                    bvid,
                    expected={},
                    retries=2,
                    retry_delay=0.0 if http_fn else 1.5,
                    http_fn=http_fn,
                )
                aid = aid or pre_view.get("aid")
                cid = cid or pre_view.get("cid")
            if not aid or not cid:
                raise RuntimeError(f"无法获取稿件 {bvid} 的 aid/cid，无法直入合集")
            add_to_season(resolved_cookie, int(section_id), int(aid), int(cid), title, http_fn=http_fn)
            season_added = True
            _emit_step(
                3,
                "add_season",
                "done",
                f"已直入合集 (section_id={int(section_id)})",
                {"season_id": int(season_id or 0), "section_id": int(section_id), "aid": aid, "cid": cid},
            )
        else:
            _emit_step(3, "add_season", "skipped", "未启用合集，已跳过")

        # Step 4: Readback verification
        current_step = 4
        current_key = "verify_readback"
        _emit_step(4, "verify_readback", "running", "正在回读 archive/view 与互动引导卡核验...", {"bvid": bvid})
        selected_topic = effective_submission.get("selected_topic")
        eff_mission_id = effective_submission.get("mission_id")
        if eff_mission_id is None and isinstance(selected_topic, dict):
            eff_mission_id = selected_topic.get("mission_id")
        eff_dolby = (
            int(effective_submission["dolby"])
            if effective_submission.get("dolby") is not None
            else int(profile.get("dolby", 1))
        )
        eff_hires = (
            int(effective_submission["hires"])
            if effective_submission.get("hires") is not None
            else int(profile.get("hires", 1))
        )
        expected_verify = {
            "title": title,
            "cover43_url": cover43_url,
            "tid": int(
                effective_submission["tid"]
                if effective_submission.get("tid") is not None
                else profile.get("tid", 231)
            ),
            "human_type2": extra_fields.get("human_type2"),
            "tags": tags,
            "topic_id": extra_fields.get("topic_id"),
            "mission_id": int(eff_mission_id) if eff_mission_id else None,
            "ai_declaration_enabled": bool(effective_submission.get("ai_declaration_enabled", True)),
            "creation_statement_id": (extra_fields.get("creation_statement") or {}).get("id"),
            "dolby": eff_dolby,
            "hires": eff_hires,
            "adorder_enabled": adorder_enabled,
            "adorder_id": extra_fields.get("adorder_id"),
            "season_enabled": season_added,
            "season_id": int(season_id) if season_id else None,
            "dtime": dtime,
        }
        verification = verify_submission(
            resolved_cookie,
            bvid,
            expected=expected_verify,
            retries=3,
            retry_delay=0.0 if http_fn else 2.0,
            http_fn=http_fn,
        )
        aid = aid or verification.get("aid")
        cid = cid or verification.get("cid")
        _emit_step(4, "verify_readback", "done", "回读核验完成", verification)

        receipt: dict[str, Any] = {
            "bvid": bvid,
            "aid": aid,
            "cid": cid,
            "url": f"https://www.bilibili.com/video/{bvid}",
            "title": title,
            "tags": tags,
            "desc": desc,
            "dynamic": dynamic,
            "cover43_url": cover43_url,
            "extra_fields": extra_fields,
            "dtime": dtime,
            "season_enabled": season_added,
            "season_id": int(season_id) if season_added and season_id else None,
            "section_id": int(section_id) if season_added and section_id else None,
            "in_season": bool(verification.get("in_season") or season_added),
            "adorder_enabled": adorder_enabled,
            "published_at": datetime.now(timezone.utc).isoformat(),
            "verification": verification,
            "steps": step_records,
        }
        core.save_receipt(pack_path, receipt)
        _emit(
            {
                "event": "complete",
                "status": "done",
                "message": f"发布与核验完成：{bvid}",
                "data": receipt,
            }
        )
        return receipt
    except Exception as exc:
        _emit_step(current_step, current_key, "error", str(exc))
        _emit({"event": "error", "status": "error", "message": str(exc), "data": {}})
        raise
