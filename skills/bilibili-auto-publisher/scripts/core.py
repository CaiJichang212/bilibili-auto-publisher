"""Core pure-stdlib module for bilibili-auto-publisher.

Provides profile loading/merging, asset discovery, binary image header
inspection, Bilibili markdown parsing, title analysis & offline fusion,
schedule validation (>= 5 min and <= 15 days), adorder double-confirm guard,
tag composition, metadata validation, and atomic draft/receipt persistence.

Requires Python 3.10+ standard library only (zero third-party dependencies).
"""

from __future__ import annotations

import copy
import json
import os
import re
import struct
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PROFILE_NAME = "vibe-coding-ganhuo"
DRAFT_FILENAME = ".bili_publish_draft.json"
RECEIPT_FILENAME = ".bili_publish_receipt.json"

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
_HOOK_PUNCTUATION = ("？", "?", "！", "!", "：", ":", "，", ",", "｜", "|", "—")
_BULLET_TITLE_RE = re.compile(r"^\s*-\s*\*\*[^*]+\*\*[：:]\s*(.+)$")
_HEADING_RE = re.compile(r"^\s*#{2,3}\s*(.+?)\s*$")
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_MIN_SCHEDULE_DIFF = 300
_MAX_SCHEDULE_DIFF = 15 * 86400
MAX_DYNAMIC_LENGTH = 233

__all__ = [
    "PLUGIN_ROOT",
    "DEFAULT_PROFILE_NAME",
    "DRAFT_FILENAME",
    "RECEIPT_FILENAME",
    "MAX_DYNAMIC_LENGTH",
    "load_profile",
    "list_profiles",
    "inspect_image_info",
    "find_assets",
    "clamp_dynamic_text",
    "parse_bili_markdown",
    "detect_keyword_stuffing",
    "analyze_title",
    "heuristic_fuse_titles",
    "validate_schedule_time",
    "check_adorder_schedule_guard",
    "compose_tags",
    "validate_submission_meta",
    "load_draft",
    "save_draft",
    "load_receipt",
    "save_receipt",
]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict with `override` recursively merged onto `base`."""
    merged = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


def _safe_read_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file():
            return None
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _resolve_home_bili_dir(home_bili_dir: Path | None) -> Path | None:
    if home_bili_dir is not None:
        return Path(home_bili_dir)
    try:
        return Path.home() / ".bilibili"
    except (OSError, RuntimeError):
        return None


def _iter_profile_files(profiles_dir: Path | None) -> list[Path]:
    if profiles_dir is None:
        return []
    try:
        if not profiles_dir.is_dir():
            return []
        return sorted(p for p in profiles_dir.iterdir() if p.is_file() and p.suffix.lower() == ".json")
    except OSError:
        return []


def _expand_cookie_path(profile: dict[str, Any]) -> dict[str, Any]:
    if isinstance(profile.get("cookie_path"), str) and profile["cookie_path"]:
        profile["cookie_path"] = os.path.expanduser(profile["cookie_path"])
    return profile


def _find_matching_profile_in_dir(profiles_dir: Path | None, target: str) -> dict[str, Any] | None:
    if profiles_dir is None:
        return None
    target_norm = target.strip()
    if not target_norm:
        return None
    for path in _iter_profile_files(profiles_dir):
        if path.stem == target_norm or path.name == target_norm:
            data = _safe_read_json(path)
            if data is not None:
                return data
    for path in _iter_profile_files(profiles_dir):
        data = _safe_read_json(path)
        if data is not None and str(data.get("profile_name", "")).strip() == target_norm:
            return data
    return None


def load_profile(
    profile_name_or_path: str | Path | None = None,
    home_bili_dir: Path | None = None,
) -> dict[str, Any]:
    """Load the base profile and deep-merge matching user profile overrides."""
    plugin_profiles_dir = PLUGIN_ROOT / "profiles"
    base_path = plugin_profiles_dir / f"{DEFAULT_PROFILE_NAME}.json"
    base: dict[str, Any] = _safe_read_json(base_path) or {}

    home_dir = _resolve_home_bili_dir(home_bili_dir)
    home_profiles_dir = (home_dir / "profiles") if home_dir is not None else None

    if profile_name_or_path is None or (isinstance(profile_name_or_path, str) and not profile_name_or_path.strip()):
        merged = copy.deepcopy(base)
        home_override = _find_matching_profile_in_dir(home_profiles_dir, DEFAULT_PROFILE_NAME)
        if home_override is None and base.get("profile_name"):
            home_override = _find_matching_profile_in_dir(home_profiles_dir, str(base["profile_name"]))
        if home_override is not None:
            merged = _deep_merge(merged, home_override)
        return _expand_cookie_path(merged)

    candidate_str = str(profile_name_or_path).strip()
    candidate_path = Path(os.path.expanduser(candidate_str))
    try:
        is_explicit_file = candidate_path.is_file()
    except OSError:
        is_explicit_file = False

    if is_explicit_file:
        override = _safe_read_json(candidate_path)
        if override is None:
            raise ValueError(f"配置文件不是有效的 JSON 对象: {candidate_path}")
        merged = _deep_merge(base, override)
        return _expand_cookie_path(merged)

    plugin_match = _find_matching_profile_in_dir(plugin_profiles_dir, candidate_str)
    home_match = _find_matching_profile_in_dir(home_profiles_dir, candidate_str)
    if home_match is None and plugin_match is not None and plugin_match.get("profile_name"):
        home_match = _find_matching_profile_in_dir(home_profiles_dir, str(plugin_match["profile_name"]))

    if plugin_match is None and home_match is None:
        raise FileNotFoundError(f"未找到配置文件: {profile_name_or_path}")

    merged = copy.deepcopy(base)
    if plugin_match is not None:
        merged = _deep_merge(merged, plugin_match)
    if home_match is not None:
        merged = _deep_merge(merged, home_match)
    return _expand_cookie_path(merged)


def list_profiles(home_bili_dir: Path | None = None) -> list[dict[str, Any]]:
    """List merged profile dicts from plugin profiles and ~/.bilibili/profiles."""
    plugin_profiles_dir = PLUGIN_ROOT / "profiles"
    base_path = plugin_profiles_dir / f"{DEFAULT_PROFILE_NAME}.json"
    base: dict[str, Any] = _safe_read_json(base_path) or {}

    home_dir = _resolve_home_bili_dir(home_bili_dir)
    home_profiles_dir = (home_dir / "profiles") if home_dir is not None else None

    entries: list[tuple[str, dict[str, Any]]] = []
    stem_to_idx: dict[str, int] = {}
    name_to_idx: dict[str, int] = {}

    for path in _iter_profile_files(plugin_profiles_dir):
        data = _safe_read_json(path)
        if data is None:
            continue
        merged = _deep_merge(base, data) if path.stem != DEFAULT_PROFILE_NAME else copy.deepcopy(data)
        idx = len(entries)
        entries.append((path.stem, merged))
        stem_to_idx[path.stem] = idx
        pname = str(merged.get("profile_name", "")).strip()
        if pname:
            name_to_idx[pname] = idx

    for path in _iter_profile_files(home_profiles_dir):
        data = _safe_read_json(path)
        if data is None:
            continue
        pname = str(data.get("profile_name", "")).strip()
        match_idx = stem_to_idx.get(path.stem)
        if match_idx is None and pname:
            match_idx = name_to_idx.get(pname)

        if match_idx is not None:
            existing_stem, existing_data = entries[match_idx]
            merged = _deep_merge(existing_data, data)
            entries[match_idx] = (existing_stem, merged)
            new_pname = str(merged.get("profile_name", "")).strip()
            if new_pname:
                name_to_idx[new_pname] = match_idx
        else:
            merged = _deep_merge(base, data)
            idx = len(entries)
            entries.append((path.stem, merged))
            stem_to_idx[path.stem] = idx
            if pname:
                name_to_idx[pname] = idx

    return [_expand_cookie_path(copy.deepcopy(item)) for _, item in entries]


def _parse_png_dimensions(fh: Any) -> tuple[int | None, int | None]:
    fh.seek(0)
    header = fh.read(24)
    if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
        width, height = struct.unpack(">II", header[16:24])
        return int(width), int(height)
    return None, None


def _parse_jpeg_dimensions(fh: Any) -> tuple[int | None, int | None]:
    fh.seek(0)
    if fh.read(2) != b"\xff\xd8":
        return None, None
    sof_markers = {
        0xC0, 0xC1, 0xC2, 0xC3,
        0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB,
        0xCD, 0xCE, 0xCF,
    }
    while True:
        byte = fh.read(1)
        if not byte:
            return None, None
        while byte != b"\xff":
            byte = fh.read(1)
            if not byte:
                return None, None
        while byte == b"\xff":
            byte = fh.read(1)
            if not byte:
                return None, None
        marker = byte[0]
        if marker in (0xD8, 0xD9, 0xDA):
            return None, None
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            continue
        len_bytes = fh.read(2)
        if len(len_bytes) < 2:
            return None, None
        seg_len = struct.unpack(">H", len_bytes)[0]
        if seg_len < 2:
            return None, None
        if marker in sof_markers:
            sof_data = fh.read(5)
            if len(sof_data) < 5:
                return None, None
            height, width = struct.unpack(">HH", sof_data[1:5])
            return int(width), int(height)
        fh.seek(seg_len - 2, os.SEEK_CUR)


def _parse_webp_dimensions(fh: Any) -> tuple[int | None, int | None]:
    fh.seek(0)
    header = fh.read(30)
    if len(header) < 16 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
        return None, None
    chunk = header[12:16]
    if chunk == b"VP8 " and len(header) >= 30:
        if header[23:26] == b"\x9d\x01\x2a":
            w_raw, h_raw = struct.unpack("<HH", header[26:30])
            return int(w_raw & 0x3FFF), int(h_raw & 0x3FFF)
    elif chunk == b"VP8L" and len(header) >= 25:
        if header[20] == 0x2F:
            bits = struct.unpack("<I", header[21:25])[0]
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
            return int(width), int(height)
    elif chunk == b"VP8X" and len(header) >= 30:
        width = int.from_bytes(header[24:27], "little") + 1
        height = int.from_bytes(header[27:30], "little") + 1
        return int(width), int(height)
    return None, None


def inspect_image_info(img_path: Path) -> dict[str, Any]:
    """Inspect PNG/JPEG/WebP image dimensions and file size using pure stdlib."""
    path = Path(img_path)
    size_bytes = path.stat().st_size
    width: int | None = None
    height: int | None = None

    with path.open("rb") as fh:
        magic = fh.read(12)
        if magic.startswith(b"\x89PNG\r\n\x1a\n"):
            width, height = _parse_png_dimensions(fh)
        elif magic.startswith(b"\xff\xd8"):
            width, height = _parse_jpeg_dimensions(fh)
        elif magic[:4] == b"RIFF" and magic[8:12] == b"WEBP":
            width, height = _parse_webp_dimensions(fh)

    return {
        "path": str(path),
        "name": path.name,
        "size_bytes": int(size_bytes),
        "width": width,
        "height": height,
    }


def find_assets(pack_dir: Path) -> dict[str, Any]:
    """Discover video, 16:9 & 4:3 covers, extra images, and Bilibili markdown in `pack_dir`."""
    directory = Path(pack_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"素材目录不存在: {directory}")

    files = sorted(
        (p for p in directory.iterdir() if p.is_file() and not p.name.startswith(".")),
        key=lambda p: p.name.lower(),
    )

    videos = [p for p in files if p.suffix.lower() == ".mp4"]
    if not videos:
        raise FileNotFoundError(f"素材目录缺少 MP4 视频文件 (*.mp4): {directory}")
    video = videos[0]

    images = [p for p in files if p.suffix.lower() in _IMAGE_EXTENSIONS]
    covers_16x9 = [p for p in images if "16x9" in p.stem.lower()]
    if not covers_16x9:
        raise FileNotFoundError(f"素材目录缺少 16:9 封面图 (*16x9*.jpg/jpeg/png/webp): {directory}")
    cover_16x9 = covers_16x9[0]

    covers_4x3 = [p for p in images if "4x3" in p.stem.lower()]
    if not covers_4x3:
        raise FileNotFoundError(f"素材目录缺少 4:3 封面图 (*4x3*.jpg/jpeg/png/webp): {directory}")
    cover_4x3 = covers_4x3[0]

    extra_images = [p for p in images if p != cover_16x9 and p != cover_4x3]

    md_files = [p for p in files if p.suffix.lower() == ".md"]
    bili_mds = [p for p in md_files if "b站" in p.name.lower()]
    if bili_mds:
        markdown = bili_mds[0]
    elif len(md_files) == 1:
        markdown = md_files[0]
    else:
        raise FileNotFoundError(f"素材目录缺少 B站发布文案 Markdown 文件 (*B站*.md): {directory}")

    return {
        "pack_dir": directory,
        "video": video,
        "cover_16x9": cover_16x9,
        "cover_4x3": cover_4x3,
        "markdown": markdown,
        "video_size_bytes": int(video.stat().st_size),
        "cover_16x9_info": inspect_image_info(cover_16x9),
        "cover_4x3_info": inspect_image_info(cover_4x3),
        "extra_images": extra_images,
    }


def clamp_dynamic_text(text: str, max_len: int = MAX_DYNAMIC_LENGTH) -> str:
    """Normalize and clamp Bilibili dynamic text to <= max_len (default 233) at a natural boundary."""
    s = (text or "").replace(r"\$", "$").strip()
    if len(s) <= max_len:
        return s

    min_cut = max_len // 2
    for idx in range(min(max_len - 1, len(s) - 1), min_cut - 1, -1):
        if s[idx] in ("！", "!", "？", "?", "。", "；", ";"):
            return s[: idx + 1].strip()

    for idx in range(min(max_len - 1, len(s) - 1), min_cut - 1, -1):
        if s[idx] in ("，", ",", "、", "：", ":"):
            return s[:idx].rstrip() + "…"

    return s[: max(1, max_len - 1)].rstrip() + "…"


def parse_bili_markdown(md_path: Path) -> dict[str, Any]:
    """Parse Bilibili publish copy markdown into raw titles, custom tags, desc, and dynamic."""
    text = Path(md_path).read_text(encoding="utf-8")
    lines = text.splitlines()

    titles_raw: list[str] = []
    custom_tags: list[str] = []
    desc_lines: list[str] = []

    section: str = "header"
    desc_stopped = False

    for line in lines:
        heading_match = _HEADING_RE.match(line)
        if heading_match:
            heading_text = heading_match.group(1).strip()
            if heading_text.startswith("一"):
                section = "titles"
            elif heading_text.startswith("二"):
                section = "tags"
            elif heading_text.startswith("三"):
                section = "desc"
                desc_stopped = False
            else:
                section = "other"
            continue

        if section in ("header", "titles"):
            m = _BULLET_TITLE_RE.match(line)
            if m:
                title_val = m.group(1).strip()
                if title_val:
                    titles_raw.append(title_val)
        elif section == "tags":
            for token in _BACKTICK_RE.findall(line):
                cleaned = token.strip()
                if cleaned:
                    custom_tags.append(cleaned)
        elif section == "desc" and not desc_stopped:
            if line.lstrip().startswith(">"):
                desc_stopped = True
                continue
            desc_lines.append(line)

    desc = "\n".join(desc_lines).strip().replace(r"\$", "$")
    first_para = desc.split("\n\n")[0].strip() if desc else ""
    dynamic = clamp_dynamic_text(first_para, MAX_DYNAMIC_LENGTH)

    return {
        "titles_raw": titles_raw,
        "custom_tags": custom_tags,
        "desc": desc,
        "dynamic": dynamic,
    }


def detect_keyword_stuffing(title: str) -> list[str]:
    """Detect common Bilibili title keyword-stuffing patterns."""
    t = (title or "").strip()
    reasons: list[str] = []
    if not t:
        return reasons

    pipe_count = t.count("｜") + t.count("|")
    if pipe_count >= 2:
        reasons.append(f"包含 {pipe_count} 个竖线分隔符（｜/|），疑似关键词堆砌")

    sep_count = t.count("、") + t.count("/")
    if sep_count >= 3:
        reasons.append(f"包含 {sep_count} 个顿号/斜杠（、/）罗列分隔符，疑似关键词堆砌")

    lowered = t.lower()
    repeated_tokens: list[str] = []

    # Check alphanumeric words of length >= 3
    word_counts: dict[str, int] = {}
    for word in re.findall(r"[a-z0-9_]{3,}", lowered):
        word_counts[word] = word_counts.get(word, 0) + 1
    for word, cnt in word_counts.items():
        if cnt >= 3:
            repeated_tokens.append(word)

    # Check non-overlapping 3+ char CJK/alnum substrings repeated >= 3 times
    if not repeated_tokens:
        seen_sub: set[str] = set()
        for seg in re.findall(r"[\u4e00-\u9fff]{3,}", lowered):
            for i in range(len(seg) - 2):
                sub = seg[i : i + 3]
                if sub in seen_sub:
                    continue
                seen_sub.add(sub)
                if lowered.count(sub) >= 3:
                    repeated_tokens.append(sub)
                    break
            if repeated_tokens:
                break

    if repeated_tokens:
        sample = "、".join(repeated_tokens[:3])
        reasons.append(f"检测到高频重复关键词（{sample} 出现 ≥3 次），疑似关键词堆砌")

    return reasons


def analyze_title(title: str) -> dict[str, Any]:
    """Analyze title length, 18~22 char mobile hook boundary, and stuffing risks."""
    t = (title or "").strip()
    length = len(t)
    hook_range = [18, 22]

    # Look for punctuation at 1-based char position 15..24 (0-based index 14..23)
    best_idx: int | None = None
    best_score: tuple[int, int] | None = None
    upper = min(24, length)
    for idx in range(14, upper):
        if t[idx] in _HOOK_PUNCTUATION:
            pos_1based = idx + 1
            in_ideal = 0 if 18 <= pos_1based <= 22 else 1
            score = (in_ideal, abs(pos_1based - 20))
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx

    if best_idx is not None:
        hook_boundary_idx = best_idx + 1
        hook_has_break = True
    else:
        hook_boundary_idx = min(20, length)
        hook_has_break = False

    hook_preview = t[:hook_boundary_idx]
    tail_preview = t[hook_boundary_idx:]
    stuffing_reasons = detect_keyword_stuffing(t)
    valid = 1 <= length <= 80

    if length == 0:
        status = "empty"
    elif length > 80:
        status = "over_limit"
    elif stuffing_reasons:
        status = "stuffing_warn"
    elif length < 35:
        status = "short"
    elif length > 55:
        status = "long"
    else:
        status = "optimal"

    warnings: list[str] = []
    if length == 0:
        warnings.append("标题为空")
    elif length > 80:
        warnings.append(f"标题超出 B站 80 字上限（当前 {length} 字）")
    elif length < 35:
        warnings.append(f"标题偏短（{length} 字，建议 35~55 字以兼顾推荐流与搜索长尾）")
    elif length > 55:
        warnings.append(f"标题偏长（{length} 字，建议控制在 35~55 字内）")

    if length >= 18 and not hook_has_break:
        warnings.append("前 15~24 字未检测到自然断句标点，移动端折叠点可能截断语义")

    warnings.extend(stuffing_reasons)

    return {
        "title": t,
        "length": length,
        "max_length": 80,
        "target_min": 35,
        "target_max": 55,
        "hook_range": hook_range,
        "hook_boundary_idx": hook_boundary_idx,
        "hook_has_break": hook_has_break,
        "hook_preview": hook_preview,
        "tail_preview": tail_preview,
        "status": status,
        "valid": valid,
        "stuffing_reasons": stuffing_reasons,
        "warnings": warnings,
    }


def _sanitize_clause(text: str) -> str:
    """Clean raw title fragments into a natural clause without pipes/list stuffing."""
    s = (text or "").strip()
    s = re.sub(r"[｜|]+", "，", s)
    s = re.sub(r"[、/]+", "与", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[，,]{2,}", "，", s)
    return s.strip(" ，,：:｜|-—")


def _extract_lead_clause(text: str, fallback_topic: str) -> str:
    """Build an 18~22 char lead clause ending with natural break punctuation."""
    cleaned = _sanitize_clause(text)
    if not cleaned:
        cleaned = f"{fallback_topic}实战效率翻倍"

    # If there is already a natural punctuation break at 1-based pos 15..23, use it
    for idx in range(14, min(23, len(cleaned))):
        if cleaned[idx] in ("？", "?", "！", "!", "：", ":", "，", ","):
            return cleaned[: idx + 1]

    if len(cleaned) > 21:
        # Prefer splitting at a space or punctuation near 18..21 if available
        cut = cleaned[:20].rstrip(" ，,：:！!？?")
        return f"{cut}！"
    if len(cleaned) < 16:
        pad = f"{cleaned}实战拆解" if len(cleaned) >= 12 else f"{cleaned}实测上手体验拆解"
        return f"{pad[:20]}："
    if cleaned[-1] in ("？", "?", "！", "!", "：", ":", "，", ","):
        return cleaned
    return f"{cleaned}："


def _fit_fused_title(lead: str, tail: str, suffix_pool: list[str]) -> str:
    """Combine lead + tail into a clean 35~55 char title without stuffing."""
    clean_tail = _sanitize_clause(tail)
    candidate = f"{lead}{clean_tail}"

    idx = 0
    while len(candidate) < 35 and idx < len(suffix_pool):
        extra = suffix_pool[idx]
        idx += 1
        if extra not in candidate:
            sep = "" if candidate.endswith(("，", "：", "！", "？")) else "，"
            candidate = f"{candidate}{sep}{extra}"

    if len(candidate) > 55:
        # Try cutting at a natural clause boundary inside 38..55
        cut_pos = -1
        for pos in range(55, 37, -1):
            if pos < len(candidate) and candidate[pos] in ("，", "。", "！", "？", " "):
                cut_pos = pos
                break
        if cut_pos > 0:
            candidate = candidate[:cut_pos].rstrip(" ，,：:")
        else:
            candidate = candidate[:54].rstrip(" ，,：:")

    # Ensure >= 35 chars if aggressive trim shortened it
    if len(candidate) < 35:
        fallback_pad = "完整实测与保姆级教程"
        needed = 38 - len(candidate)
        candidate = f"{candidate}{fallback_pad[: max(needed, 4)]}"

    return candidate[:80]


def heuristic_fuse_titles(
    titles_raw: list[str],
    custom_tags: list[str] | None = None,
) -> list[str]:
    """Offline fallback generating 3 distinct fused titles in 35~55 chars without stuffing."""
    cleaned_raws = [_sanitize_clause(t) for t in (titles_raw or []) if _sanitize_clause(t)]
    tags = [str(t).strip() for t in (custom_tags or []) if str(t).strip()]

    primary_tag = tags[0] if tags else "AI编程"
    secondary_tag = tags[1] if len(tags) > 1 else "自动化工作流"
    tertiary_tag = tags[2] if len(tags) > 2 else "实战教程"

    if not cleaned_raws:
        cleaned_raws = [
            f"{primary_tag}全流程效率提升实测",
            f"手把手搭建{primary_tag}与{secondary_tag}",
            f"用{primary_tag}彻底重构你的开发体验",
        ]

    # Build 3 distinct lead + tail combinations
    tail_templates = [
        lambda sib: f"{sib}，手把手带你打通{secondary_tag}完整实战流程",
        lambda sib: f"实测{primary_tag}核心玩法，{sib}保姆级上手与避坑指南",
        lambda sib: f"从零配置{secondary_tag}到落地演示，一文讲透{tertiary_tag}技巧",
    ]
    suffix_pools = [
        ["保姆级配置与实测演示", "小白也能直接抄作业", "完整源码与工作流拆解"],
        ["全流程实战避坑拆解", "附详细参数与实测对比", "效率直接拉满"],
        ["从零上手到项目落地", "实战干货一次讲透", "值得收藏反复对照"],
    ]

    results: list[str] = []
    seen: set[str] = set()

    for i in range(3):
        lead_src = cleaned_raws[i % len(cleaned_raws)]
        sib_src = cleaned_raws[(i + 1) % len(cleaned_raws)] if len(cleaned_raws) > 1 else f"{primary_tag}{secondary_tag}"
        lead = _extract_lead_clause(lead_src, primary_tag)

        # Avoid repeating identical leading words in tail
        sib_clause = sib_src
        if sib_clause[:6] == lead_src[:6] and len(cleaned_raws) > 2:
            sib_clause = cleaned_raws[(i + 2) % len(cleaned_raws)]
        if sib_clause[:6] == lead_src[:6]:
            sib_clause = f"{secondary_tag}与{tertiary_tag}实战拆解"

        tail = tail_templates[i](sib_clause[:22])
        fused = _fit_fused_title(lead, tail, suffix_pools[i])

        # Guard against rare duplicate or stuffing
        if fused in seen or detect_keyword_stuffing(fused):
            alt_tail = f"深度实测{secondary_tag}与{tertiary_tag}全流程方案（第{i + 1}版视角）"
            fused = _fit_fused_title(lead, alt_tail, suffix_pools[i])

        seen.add(fused)
        results.append(fused)

    return results


def validate_schedule_time(
    at_value: str | int | float | None,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Validate immediate or scheduled publish time (enforces >= 5 min and <= 15 days)."""
    if at_value is None or (isinstance(at_value, str) and not at_value.strip()):
        return {
            "mode": "immediate",
            "dtime": None,
            "display": None,
            "diff_seconds": None,
            "valid": True,
            "error": None,
        }

    now = int(now_ts) if now_ts is not None else int(time.time())
    ts: int | None = None

    if isinstance(at_value, bool):
        return {
            "mode": "scheduled",
            "dtime": None,
            "display": None,
            "diff_seconds": None,
            "valid": False,
            "error": f"无效的定时发布时间: {at_value}",
        }
    if isinstance(at_value, (int, float)):
        ts = int(at_value)
    elif isinstance(at_value, str):
        raw = at_value.strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", raw):
            ts = int(float(raw))
        else:
            parsed_dt: datetime | None = None
            for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
                try:
                    parsed_dt = datetime.strptime(raw, fmt)
                    break
                except ValueError:
                    continue
            if parsed_dt is None:
                try:
                    parsed_dt = datetime.fromisoformat(raw)
                except ValueError:
                    parsed_dt = None
            if parsed_dt is not None:
                ts = int(parsed_dt.timestamp())

    if ts is None:
        return {
            "mode": "scheduled",
            "dtime": None,
            "display": None,
            "diff_seconds": None,
            "valid": False,
            "error": f"无法解析定时发布时间: {at_value}（支持 YYYY-MM-DD HH:MM / YYYY-MM-DDTHH:MM / Unix 时间戳）",
        }

    diff = ts - now
    display = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")

    if diff < _MIN_SCHEDULE_DIFF:
        return {
            "mode": "scheduled",
            "dtime": ts,
            "display": display,
            "diff_seconds": diff,
            "valid": False,
            "error": f"定时发布时间必须距当前至少 5 分钟（300 秒），当前仅差 {diff} 秒",
        }
    if diff > _MAX_SCHEDULE_DIFF:
        return {
            "mode": "scheduled",
            "dtime": ts,
            "display": display,
            "diff_seconds": diff,
            "valid": False,
            "error": "定时发布时间不能超过 15 天（1296000 秒）",
        }

    return {
        "mode": "scheduled",
        "dtime": ts,
        "display": display,
        "diff_seconds": diff,
        "valid": True,
        "error": None,
    }


def check_adorder_schedule_guard(
    adorder_enabled: bool,
    dtime: int | None,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Guard requiring double confirmation when adorder binding and scheduling are both active."""
    requires_double_confirm = bool(adorder_enabled and dtime)
    is_confirmed = bool(confirmed or not requires_double_confirm)
    warning = (
        "已同时开启商单/推广单绑定(adorder_id)与定时发布(dtime)，请二次确认定时排期与商单审核时间无冲突"
        if requires_double_confirm
        else None
    )
    return {
        "requires_double_confirm": requires_double_confirm,
        "confirmed": is_confirmed,
        "warning": warning,
    }


def compose_tags(selected_topic: dict[str, Any] | None, custom_tags: list[str]) -> list[str]:
    """Compose final tag list: slot 0 = activity/topic tag + up to 9 deduplicated custom tags."""
    result: list[str] = []
    seen: set[str] = set()

    if isinstance(selected_topic, dict):
        topic_name = str(selected_topic.get("name") or "").strip()
        if topic_name:
            result.append(topic_name)
            seen.add(topic_name.casefold())

    for raw in custom_tags or []:
        tag = str(raw).strip()
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
        if len(result) >= 10:
            break

    return result


def validate_submission_meta(
    title: str,
    tags: list[str],
    desc: str,
    dynamic: str = "",
) -> list[str]:
    """Validate Bilibili submission title, tags, description, and dynamic constraints."""
    errors: list[str] = []
    title_str = title if isinstance(title, str) else ""
    if len(title_str.strip()) < 1:
        errors.append("标题不能为空")
    elif len(title_str) > 80:
        errors.append(f"标题超过 80 字上限（当前 {len(title_str)} 字）")

    tag_list = list(tags or [])
    if len(tag_list) < 1:
        errors.append("至少需要 1 个标签")
    elif len(tag_list) > 10:
        errors.append(f"标签数量超过 10 个上限（当前 {len(tag_list)} 个）")

    for idx, tag in enumerate(tag_list):
        tag_str = str(tag)
        if len(tag_str.strip()) < 1:
            errors.append(f"第 {idx + 1} 个标签不能为空")
        elif len(tag_str) > 20:
            errors.append(f"标签「{tag_str}」超过 20 字上限（当前 {len(tag_str)} 字）")

    desc_str = desc if isinstance(desc, str) else ""
    if len(desc_str) > 2000:
        errors.append(f"简介超过 2000 字上限（当前 {len(desc_str)} 字）")

    dynamic_str = dynamic if isinstance(dynamic, str) else ""
    if len(dynamic_str) > MAX_DYNAMIC_LENGTH:
        errors.append(f"空间动态超过 {MAX_DYNAMIC_LENGTH} 字上限（当前 {len(dynamic_str)} 字）")

    return errors


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(payload, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, path)
        return path
    except Exception:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def load_draft(pack_dir: Path) -> dict[str, Any] | None:
    """Load `.bili_publish_draft.json` from `pack_dir`, or None if missing."""
    return _safe_read_json(Path(pack_dir) / DRAFT_FILENAME)


def save_draft(pack_dir: Path, draft: dict[str, Any]) -> Path:
    """Atomically save `.bili_publish_draft.json` into `pack_dir`."""
    return _atomic_write_json(Path(pack_dir) / DRAFT_FILENAME, draft)


def load_receipt(pack_dir: Path) -> dict[str, Any] | None:
    """Load `.bili_publish_receipt.json` from `pack_dir`, or None if missing."""
    return _safe_read_json(Path(pack_dir) / RECEIPT_FILENAME)


def save_receipt(pack_dir: Path, receipt: dict[str, Any]) -> Path:
    """Atomically save `.bili_publish_receipt.json` into `pack_dir`."""
    return _atomic_write_json(Path(pack_dir) / RECEIPT_FILENAME, receipt)
