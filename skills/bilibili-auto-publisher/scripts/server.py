#!/usr/bin/env python3
"""Local HTTP + SSE visual preview and publish server for bilibili-auto-publisher.

Pure Python 3.10+ standard library only (zero external dependencies).
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.parse
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bili_api  # noqa: E402
import core  # noqa: E402

WEB_DIR = SCRIPTS_DIR / "web"
INDEX_HTML_PATH = WEB_DIR / "index.html"
MAX_COVER_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


def _normalize_fused_titles(
    fused_titles: list[str] | None,
    raw_titles: list[str],
    custom_tags: list[str],
) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for t in fused_titles or []:
        s = str(t or "").strip()
        if s and s not in seen:
            result.append(s)
            seen.add(s)
    if len(result) < 3:
        fallback = core.heuristic_fuse_titles(raw_titles, custom_tags)
        for t in fallback:
            s = str(t or "").strip()
            if s and s not in seen:
                result.append(s)
                seen.add(s)
            if len(result) >= 3:
                break
    return result[:3]


def _default_config_from_profile(profile: dict[str, Any]) -> dict[str, Any]:
    raw_mark = str(profile.get("neutral_mark") or "").strip()
    if not raw_mark or raw_mark == "作者声明：该视频使用人工智能合成技术":
        neutral_mark = "含AI生成内容"
    else:
        neutral_mark = raw_mark
    cs_id = int(profile.get("creation_statement_id", 1))
    season_id = profile.get("season_id")
    section_id = profile.get("section_id")
    adorder_id = profile.get("adorder_id")
    return {
        "tid": int(profile.get("tid", 231)),
        "human_type2": profile.get("human_type2", 1011),
        "copyright": int(profile.get("copyright", 1)),
        "no_reprint": int(profile.get("no_reprint", 1)),
        "ai_declaration_enabled": bool(cs_id > 0 or profile.get("neutral_mark")),
        "creation_statement_id": cs_id,
        "neutral_mark": neutral_mark,
        "dolby": int(profile.get("dolby", 1)),
        "hires": int(profile.get("hires", 1)),
        "season_enabled": bool(season_id and section_id),
        "season_id": int(season_id) if season_id is not None else None,
        "section_id": int(section_id) if section_id is not None else None,
        "adorder_enabled": bool(adorder_id),
        "adorder_id": int(adorder_id) if adorder_id is not None else None,
        "adorder_type": int(profile.get("adorder_type", 2)),
        "schedule_mode": "immediate",
        "schedule_at": "",
    }


def _sanitize_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in profile.items() if "sessdata" not in k.lower()}


def build_initial_context(
    pack_dir: Path,
    profile: dict[str, Any],
    fused_titles: list[str] | None = None,
    manual_topic: str | None = None,
    offline: bool = False,
    http_fn=None,
    cmd_runner=None,
) -> dict[str, Any]:
    """Assemble the complete initial studio state for a content pack directory."""
    pack_path = Path(pack_dir).resolve()
    assets = core.find_assets(pack_path)
    parsed = core.parse_bili_markdown(assets["markdown"])
    draft = core.load_draft(pack_path)
    receipt = core.load_receipt(pack_path)

    raw_titles = list(parsed.get("titles_raw") or [])
    md_tags = list(parsed.get("custom_tags") or [])
    final_fused = _normalize_fused_titles(fused_titles, raw_titles, md_tags)

    cookie_path = Path(
        os.path.expanduser(str(profile.get("cookie_path", "~/.bilibili/cookies.json")))
    )
    preflight = bili_api.fetch_preflight_bundle(
        cookie_path=cookie_path,
        profile=profile,
        meta=parsed,
        manual_topic=manual_topic,
        offline=offline,
        http_fn=http_fn,
        cmd_runner=cmd_runner,
    )

    config = _default_config_from_profile(profile)
    active_title = (
        final_fused[0]
        if final_fused
        else (raw_titles[0] if raw_titles else "")
    )
    selected_topic = preflight.get("selected_topic")
    candidate_topics = list(preflight.get("candidate_topics") or [])
    custom_tags = list(md_tags[:9])
    desc = str(parsed.get("desc") or "")
    dynamic = str(parsed.get("dynamic") or "")

    cover_16x9_path = Path(assets["cover_16x9"])
    cover_4x3_path = Path(assets["cover_4x3"])
    cover_16x9_info = dict(assets["cover_16x9_info"])
    cover_4x3_info = dict(assets["cover_4x3_info"])

    # Restore saved draft fields if present (CLI explicit overrides take precedence)
    if isinstance(draft, dict):
        if not fused_titles and draft.get("active_title"):
            active_title = str(draft["active_title"])
        if not manual_topic and isinstance(draft.get("selected_topic"), dict):
            selected_topic = draft["selected_topic"]
        if isinstance(draft.get("custom_tags"), list):
            custom_tags = [str(t).strip() for t in draft["custom_tags"] if str(t).strip()][:9]
        if "desc" in draft and isinstance(draft["desc"], str):
            desc = draft["desc"].replace(r"\$", "$")
        if "dynamic" in draft and isinstance(draft["dynamic"], str):
            draft_dyn = draft["dynamic"].replace(r"\$", "$")
            raw_first_para = desc.split("\n\n")[0].strip() if desc else ""
            if len(draft_dyn) > core.MAX_DYNAMIC_LENGTH and draft_dyn.strip() == raw_first_para:
                draft_dyn = core.clamp_dynamic_text(draft_dyn, core.MAX_DYNAMIC_LENGTH)
            dynamic = draft_dyn
        if isinstance(draft.get("config"), dict):
            for k, v in draft["config"].items():
                if k in config:
                    config[k] = v
            if config.get("neutral_mark") == "作者声明：该视频使用人工智能合成技术":
                config["neutral_mark"] = "含AI生成内容"
                config["creation_statement_id"] = 1
        for slot_key, attr in (("cover_16x9_path", "16x9"), ("cover_4x3_path", "4x3")):
            p_str = draft.get(slot_key)
            if p_str:
                cand = Path(p_str)
                if cand.is_file():
                    try:
                        info = core.inspect_image_info(cand)
                        if attr == "16x9":
                            cover_16x9_path = cand
                            cover_16x9_info = info
                        else:
                            cover_4x3_path = cand
                            cover_4x3_info = info
                    except Exception:
                        pass

    return {
        "pack_dir": pack_path,
        "video_path": Path(assets["video"]),
        "video_size_bytes": int(assets["video_size_bytes"]),
        "markdown_path": Path(assets["markdown"]),
        "extra_images": [str(p) for p in assets.get("extra_images", [])],
        "cover_16x9_path": cover_16x9_path,
        "cover_16x9_info": cover_16x9_info,
        "cover_4x3_path": cover_4x3_path,
        "cover_4x3_info": cover_4x3_info,
        "cover_version": 1,
        "fused_titles": final_fused,
        "raw_titles": raw_titles,
        "active_title": active_title,
        "selected_topic": selected_topic,
        "candidate_topics": candidate_topics,
        "custom_tags": custom_tags,
        "desc": desc,
        "dynamic": dynamic,
        "profile": dict(profile),
        "cookie_path": cookie_path,
        "config": config,
        "seasons": list(preflight.get("seasons") or []),
        "guide_card": dict(preflight.get("guide_card") or {}),
        "online": bool(preflight.get("online", False)),
        "preflight_errors": list(preflight.get("errors") or []),
        "draft": draft,
        "receipt": receipt,
        "offline": bool(offline),
        "http_fn": http_fn,
        "cmd_runner": cmd_runner,
    }


def _serialize_state(ctx: dict[str, Any]) -> dict[str, Any]:
    ver = int(ctx.get("cover_version", 1))
    active_title = str(ctx.get("active_title") or "")
    selected_topic = ctx.get("selected_topic")
    custom_tags = list(ctx.get("custom_tags") or [])
    composed_tags = core.compose_tags(selected_topic, custom_tags)

    video_path: Path = ctx["video_path"]
    c16_info = dict(ctx["cover_16x9_info"])
    c16_info["media_url"] = f"/api/media/cover16x9?v={ver}"
    c43_info = dict(ctx["cover_4x3_info"])
    c43_info["media_url"] = f"/api/media/cover4x3?v={ver}"

    return {
        "pack_dir": str(ctx["pack_dir"]),
        "assets": {
            "video": {
                "path": str(video_path),
                "name": video_path.name,
                "size_bytes": int(ctx.get("video_size_bytes", 0)),
                "media_url": "/api/media/video",
            },
            "cover_16x9": c16_info,
            "cover_4x3": c43_info,
            "markdown": str(ctx["markdown_path"]),
            "extra_images": list(ctx.get("extra_images") or []),
        },
        "fused_titles": list(ctx.get("fused_titles") or []),
        "raw_titles": list(ctx.get("raw_titles") or []),
        "active_title": active_title,
        "title_analysis": core.analyze_title(active_title),
        "selected_topic": selected_topic,
        "candidate_topics": list(ctx.get("candidate_topics") or []),
        "custom_tags": custom_tags,
        "composed_tags": composed_tags,
        "desc": str(ctx.get("desc") or ""),
        "dynamic": str(ctx.get("dynamic") or ""),
        "profile": _sanitize_profile(ctx.get("profile") or {}),
        "config": dict(ctx.get("config") or {}),
        "seasons": list(ctx.get("seasons") or []),
        "guide_card": dict(ctx.get("guide_card") or {}),
        "online": bool(ctx.get("online", False)),
        "preflight_errors": list(ctx.get("preflight_errors") or []),
        "draft": ctx.get("draft"),
        "receipt": ctx.get("receipt"),
        "server_now_ts": int(time.time()),
    }


def _detect_image_ext(filename: str, raw: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp"):
        return ext
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"\xff\xd8"):
        return ".jpg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    return ".png"


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    m = re.match(r"^bytes=(\d*)-(\d*)$", range_header.strip())
    if not m:
        return None
    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        return None
    if not start_s:
        suffix_len = int(end_s)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
    if start >= file_size or start > end:
        return None
    end = min(end, file_size - 1)
    return start, end


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        context: dict[str, Any],
    ) -> None:
        self.studio_context = context
        self.state_lock = threading.Lock()
        self.jobs: dict[str, dict[str, Any]] = {}
        super().__init__(server_address, handler_cls)


class StudioRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: StudioHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        # Keep stdout clean when invoked with --json or in unit tests
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > MAX_COVER_UPLOAD_BYTES * 2:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON 请求体必须为对象")
        return data

    def _build_draft_payload(self, ctx: dict[str, Any]) -> dict[str, Any]:
        return {
            "active_title": ctx.get("active_title", ""),
            "selected_topic": ctx.get("selected_topic"),
            "custom_tags": list(ctx.get("custom_tags") or []),
            "desc": ctx.get("desc", ""),
            "dynamic": ctx.get("dynamic", ""),
            "config": dict(ctx.get("config") or {}),
            "cover_16x9_path": str(ctx["cover_16x9_path"]),
            "cover_4x3_path": str(ctx["cover_4x3_path"]),
            "updated_at": int(time.time()),
        }

    def _apply_updates_to_context(
        self, ctx: dict[str, Any], body: dict[str, Any]
    ) -> None:
        if "active_title" in body and isinstance(body["active_title"], str):
            ctx["active_title"] = body["active_title"]
        elif "title" in body and isinstance(body["title"], str):
            ctx["active_title"] = body["title"]
        if "selected_topic" in body:
            st = body["selected_topic"]
            ctx["selected_topic"] = st if isinstance(st, dict) else None
        if "custom_tags" in body and isinstance(body["custom_tags"], list):
            ctx["custom_tags"] = [
                str(t).strip() for t in body["custom_tags"] if str(t).strip()
            ][:10]
        if "desc" in body and isinstance(body["desc"], str):
            ctx["desc"] = body["desc"]
        if "dynamic" in body and isinstance(body["dynamic"], str):
            ctx["dynamic"] = body["dynamic"]
        if isinstance(body.get("config"), dict):
            ctx["config"].update(body["config"])

    def _serve_video(self, head_only: bool = False) -> None:
        with self.server.state_lock:
            video_path: Path = self.server.studio_context["video_path"]
        if not video_path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "视频文件不存在"})
            return

        file_size = video_path.stat().st_size
        range_header = self.headers.get("Range")
        start = 0
        end = file_size - 1
        status = HTTPStatus.OK

        if range_header:
            parsed = _parse_range_header(range_header, file_size)
            if parsed is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = parsed
            status = HTTPStatus.PARTIAL_CONTENT

        content_length = (end - start) + 1 if file_size > 0 else 0
        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
        self.send_header("Content-Length", str(content_length))
        self.end_headers()

        if head_only or content_length == 0:
            return

        try:
            with video_path.open("rb") as fh:
                fh.seek(start)
                remaining = content_length
                while remaining > 0:
                    chunk = fh.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _serve_cover(self, slot: str) -> None:
        with self.server.state_lock:
            key = "cover_16x9_path" if slot == "16x9" else "cover_4x3_path"
            img_path: Path = self.server.studio_context[key]
        if not img_path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "封面文件不存在"})
            return
        mime, _ = mimetypes.guess_type(img_path.name)
        data = img_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "image/jpeg")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_topics_search(self, query: dict[str, list[str]]) -> None:
        kw = (query.get("q") or [""])[0].strip()
        with self.server.state_lock:
            ctx = self.server.studio_context
            if not kw:
                topics = list(ctx.get("candidate_topics") or [])
                self._send_json(HTTPStatus.OK, {"ok": True, "topics": topics})
                return
            cookie_path = ctx["cookie_path"]
            content_text = " ".join(
                [
                    str(ctx.get("active_title") or ""),
                    " ".join(ctx.get("custom_tags") or []),
                    str(ctx.get("desc") or "")[:300],
                ]
            )
            http_fn = ctx.get("http_fn")
            offline = bool(ctx.get("offline", False))

        if offline and http_fn is None:
            with self.server.state_lock:
                cands = list(self.server.studio_context.get("candidate_topics") or [])
            matched = [
                t
                for t in cands
                if kw.lower() in str(t.get("name", "")).lower()
                or kw.lower() in str(t.get("description", "")).lower()
            ]
            self._send_json(HTTPStatus.OK, {"ok": True, "topics": matched, "offline": True})
            return

        try:
            topics = bili_api.search_topics_online(
                cookie_path=cookie_path,
                keyword=kw,
                content_text=content_text,
                http_fn=http_fn,
            )
            self._send_json(HTTPStatus.OK, {"ok": True, "topics": topics})
        except Exception as exc:
            self._send_json(
                HTTPStatus.OK,
                {"ok": False, "error": f"话题搜索失败: {exc}", "topics": []},
            )

    def _handle_cover_select(self) -> None:
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        slot = str(body.get("slot") or "").strip()
        if slot not in ("16x9", "4x3"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "slot 必须为 '16x9' 或 '4x3'"},
            )
            return

        with self.server.state_lock:
            pack_dir: Path = self.server.studio_context["pack_dir"]

        target_path: Path | None = None
        if body.get("data_base64"):
            raw_b64 = str(body["data_base64"]).strip()
            if "," in raw_b64 and raw_b64.startswith("data:"):
                raw_b64 = raw_b64.split(",", 1)[1]
            try:
                img_bytes = base64.b64decode(raw_b64, validate=False)
            except Exception as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": f"Base64 解码失败: {exc}"},
                )
                return
            if not img_bytes or len(img_bytes) > MAX_COVER_UPLOAD_BYTES:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "封面文件为空或超过 20MB 限制"},
                )
                return
            orig_name = str(body.get("filename") or f"cover_{slot}.png")
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(orig_name).name)
            if not safe_name or safe_name.startswith("."):
                safe_name = f"cover_{slot}"
            ext = _detect_image_ext(safe_name, img_bytes)
            if not safe_name.lower().endswith(ext):
                safe_name = f"{Path(safe_name).stem}{ext}"
            covers_dir = pack_dir / ".bili_covers"
            covers_dir.mkdir(parents=True, exist_ok=True)
            target_path = covers_dir / f"custom_{slot}_{safe_name}"
            target_path.write_bytes(img_bytes)
        elif body.get("local_path"):
            cand = Path(str(body["local_path"])).expanduser()
            if not cand.is_absolute():
                cand = (pack_dir / cand).resolve()
            else:
                cand = cand.resolve()
            try:
                inside = cand.is_relative_to(pack_dir)
            except AttributeError:
                inside = str(cand).startswith(str(pack_dir))
            if not inside or not cand.is_file():
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "本地封面路径必须位于当前素材包目录内且存在"},
                )
                return
            target_path = cand
        else:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "需要提供 data_base64 或 local_path"},
            )
            return

        info = core.inspect_image_info(target_path)
        with self.server.state_lock:
            ctx = self.server.studio_context
            if slot == "16x9":
                ctx["cover_16x9_path"] = target_path
                ctx["cover_16x9_info"] = info
            else:
                ctx["cover_4x3_path"] = target_path
                ctx["cover_4x3_info"] = info
            ctx["cover_version"] = int(ctx.get("cover_version", 1)) + 1
            ver = ctx["cover_version"]
            draft_payload = self._build_draft_payload(ctx)
            core.save_draft(pack_dir, draft_payload)
            ctx["draft"] = draft_payload

        media_url = f"/api/media/cover{slot}?v={ver}"
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "slot": slot,
                "cover_info": info,
                "media_url": media_url,
            },
        )

    def _handle_draft_save(self) -> None:
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        with self.server.state_lock:
            ctx = self.server.studio_context
            self._apply_updates_to_context(ctx, body)
            draft_payload = self._build_draft_payload(ctx)
            core.save_draft(ctx["pack_dir"], draft_payload)
            ctx["draft"] = draft_payload

        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "draft": draft_payload, "saved_at": draft_payload["updated_at"]},
        )

    def _handle_publish_start(self) -> None:
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        with self.server.state_lock:
            ctx = self.server.studio_context
            self._apply_updates_to_context(ctx, body)
            pack_dir: Path = ctx["pack_dir"]
            profile = dict(ctx["profile"])
            cookie_path: Path = ctx["cookie_path"]
            http_fn = ctx.get("http_fn")
            cmd_runner = ctx.get("cmd_runner")

            active_title = str(ctx.get("active_title") or "").strip()
            selected_topic = ctx.get("selected_topic")
            custom_tags = list(ctx.get("custom_tags") or [])
            composed_tags = core.compose_tags(selected_topic, custom_tags)
            desc = str(ctx.get("desc") or "")
            dynamic = str(ctx.get("dynamic") or "")
            cfg = dict(ctx.get("config") or {})
            cover_16x9_path = ctx["cover_16x9_path"]
            cover_4x3_path = ctx["cover_4x3_path"]
            video_path = ctx["video_path"]

        force = bool(body.get("force", False))
        existing_receipt = core.load_receipt(pack_dir)
        if existing_receipt and not force:
            self._send_json(
                HTTPStatus.CONFLICT,
                {
                    "ok": False,
                    "code": "DUPLICATE_RECEIPT",
                    "error": f"素材包已存在发布回执 (BV: {existing_receipt.get('bvid', '未知')})，如需重复投稿请显式开启强制重新投稿。",
                    "receipt": existing_receipt,
                },
            )
            return

        # Schedule validation
        schedule_mode = str(
            body.get("schedule_mode") or cfg.get("schedule_mode") or "immediate"
        )
        schedule_at_raw = body.get("dtime")
        if schedule_at_raw is None:
            schedule_at_raw = (
                body.get("schedule_at")
                if "schedule_at" in body
                else cfg.get("schedule_at")
            )
        dtime: int | None = None
        if schedule_mode == "scheduled" or (
            schedule_mode != "immediate" and schedule_at_raw
        ):
            sched = core.validate_schedule_time(schedule_at_raw)
            if not sched.get("valid") or not sched.get("dtime"):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {
                        "ok": False,
                        "code": "INVALID_SCHEDULE",
                        "error": sched.get("error") or "定时发布时间无效（需 ≥5 分钟且 ≤15 天）",
                    },
                )
                return
            dtime = int(sched["dtime"])

        # Adorder + Schedule double-confirmation guard
        adorder_enabled = bool(cfg.get("adorder_enabled", False))
        adorder_confirmed = bool(body.get("adorder_schedule_confirmed", False))
        guard = core.check_adorder_schedule_guard(
            adorder_enabled=adorder_enabled,
            dtime=dtime,
            confirmed=adorder_confirmed,
        )
        if guard.get("requires_double_confirm") and not guard.get("confirmed"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "ok": False,
                    "code": "ADORDER_SCHEDULE_LOCK_UNCONFIRMED",
                    "error": guard.get("warning")
                    or "同时开启视频带货与定时发布时，必须二次确认定时锁死风险。",
                },
            )
            return

        # Metadata validation
        meta_errors = core.validate_submission_meta(active_title, composed_tags, desc, dynamic)
        if meta_errors:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "ok": False,
                    "code": "VALIDATION_ERROR",
                    "error": "；".join(meta_errors),
                    "errors": meta_errors,
                },
            )
            return

        # Save draft before starting job
        with self.server.state_lock:
            draft_payload = self._build_draft_payload(self.server.studio_context)
            core.save_draft(pack_dir, draft_payload)
            self.server.studio_context["draft"] = draft_payload

        submission: dict[str, Any] = {
            "title": active_title,
            "tags": composed_tags,
            "custom_tags": custom_tags,
            "selected_topic": selected_topic,
            "topic_id": selected_topic.get("topic_id") if isinstance(selected_topic, dict) else None,
            "mission_id": selected_topic.get("mission_id") if isinstance(selected_topic, dict) else None,
            "desc": desc,
            "dynamic": dynamic,
            "tid": int(cfg.get("tid", 231)),
            "human_type2": cfg.get("human_type2", 1011),
            "copyright": int(cfg.get("copyright", 1)),
            "no_reprint": int(cfg.get("no_reprint", 1)),
            "ai_declaration_enabled": bool(cfg.get("ai_declaration_enabled", True)),
            "creation_statement_id": int(cfg.get("creation_statement_id") or 1),
            "neutral_mark": str(cfg.get("neutral_mark") or "含AI生成内容"),
            "dolby": int(cfg.get("dolby", 1)),
            "hires": int(cfg.get("hires", 1)),
            "season_enabled": bool(cfg.get("season_enabled", False)),
            "season_id": cfg.get("season_id"),
            "section_id": cfg.get("section_id"),
            "adorder_enabled": adorder_enabled,
            "adorder_id": cfg.get("adorder_id"),
            "adorder_type": int(cfg.get("adorder_type", 2)),
            "dtime": dtime,
            "adorder_schedule_confirmed": adorder_confirmed,
            "force": force,
            "video_path": str(video_path),
            "cover_16x9_path": str(cover_16x9_path),
            "cover_4x3_path": str(cover_4x3_path),
        }

        job_id = uuid.uuid4().hex[:12]
        job: dict[str, Any] = {
            "id": job_id,
            "status": "running",
            "events": [],
            "cond": threading.Condition(),
            "receipt": None,
            "error": None,
            "started_at": int(time.time()),
        }
        with self.server.state_lock:
            self.server.jobs[job_id] = job

        def _push_event(ev: dict[str, Any]) -> None:
            cond: threading.Condition = job["cond"]
            with cond:
                job["events"].append(ev)
                cond.notify_all()

        def _worker() -> None:
            try:
                receipt = bili_api.execute_publish_pipeline(
                    pack_dir=pack_dir,
                    submission=submission,
                    profile=profile,
                    cookie_path=cookie_path,
                    on_event=_push_event,
                    http_fn=http_fn,
                    cmd_runner=cmd_runner,
                )
                with self.server.state_lock:
                    self.server.studio_context["receipt"] = receipt
                cond: threading.Condition = job["cond"]
                with cond:
                    job["receipt"] = receipt
                    job["status"] = "complete"
                    has_complete = any(
                        e.get("event") == "complete" for e in job["events"]
                    )
                    if not has_complete:
                        job["events"].append(
                            {
                                "event": "complete",
                                "message": "发布与核验流程已完成",
                                "receipt": receipt,
                            }
                        )
                    cond.notify_all()
            except Exception as exc:
                cond = job["cond"]
                with cond:
                    job["error"] = str(exc)
                    job["status"] = "error"
                    job["events"].append(
                        {
                            "event": "error",
                            "message": str(exc),
                            "error": str(exc),
                        }
                    )
                    cond.notify_all()

        t = threading.Thread(target=_worker, name=f"bili-publish-{job_id}", daemon=True)
        t.start()
        self._send_json(HTTPStatus.OK, {"ok": True, "job_id": job_id})

    def _handle_publish_stream(self, query: dict[str, list[str]]) -> None:
        job_id = (query.get("job_id") or [""])[0].strip()
        with self.server.state_lock:
            job = self.server.jobs.get(job_id)
        if not job:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "任务不存在"})
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        idx = 0
        cond: threading.Condition = job["cond"]
        try:
            while True:
                with cond:
                    while idx >= len(job["events"]) and job["status"] == "running":
                        notified = cond.wait(timeout=15.0)
                        if not notified and idx >= len(job["events"]) and job["status"] == "running":
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                    batch = list(job["events"][idx:])
                    status = job["status"]
                    idx += len(batch)

                for ev in batch:
                    ev_name = str(ev.get("event") or "message")
                    payload = json.dumps(ev, ensure_ascii=False)
                    chunk = f"event: {ev_name}\ndata: {payload}\n\n".encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()

                if status in ("complete", "error") and idx >= len(job["events"]):
                    break
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_publish_status(self, query: dict[str, list[str]]) -> None:
        job_id = (query.get("job_id") or [""])[0].strip()
        with self.server.state_lock:
            job = self.server.jobs.get(job_id)
        if not job:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "任务不存在"})
            return
        with job["cond"]:
            payload = {
                "ok": True,
                "job_id": job_id,
                "status": job["status"],
                "events": list(job["events"]),
                "receipt": job["receipt"],
                "error": job["error"],
            }
        self._send_json(HTTPStatus.OK, payload)

    def do_HEAD(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/api/media/video":
            self._serve_video(head_only=True)
            return
        self.send_response(HTTPStatus.NOT_FOUND)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            if not INDEX_HTML_PATH.is_file():
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"ok": False, "error": "web/index.html 缺失"},
                )
                return
            data = INDEX_HTML_PATH.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/health":
            with self.server.state_lock:
                pack_dir = str(self.server.studio_context["pack_dir"])
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "service": "bilibili-auto-publisher",
                    "pid": os.getpid(),
                    "pack_dir": pack_dir,
                },
            )
            return

        if path == "/api/state":
            with self.server.state_lock:
                state = _serialize_state(self.server.studio_context)
            self._send_json(HTTPStatus.OK, state)
            return

        if path == "/api/media/video":
            self._serve_video(head_only=False)
            return

        if path == "/api/media/cover16x9":
            self._serve_cover("16x9")
            return

        if path == "/api/media/cover4x3":
            self._serve_cover("4x3")
            return

        if path == "/api/topics/search":
            self._handle_topics_search(query)
            return

        if path == "/api/publish/stream":
            self._handle_publish_stream(query)
            return

        if path == "/api/publish/status":
            self._handle_publish_status(query)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"未知接口: {path}"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path == "/api/title/analyze":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            analysis = core.analyze_title(str(body.get("title") or ""))
            self._send_json(HTTPStatus.OK, {"ok": True, "analysis": analysis, **analysis})
            return

        if path == "/api/cover/select":
            self._handle_cover_select()
            return

        if path == "/api/draft":
            self._handle_draft_save()
            return

        if path == "/api/publish":
            self._handle_publish_start()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"未知接口: {path}"})


def create_studio_server(
    context: dict[str, Any],
    host: str = "127.0.0.1",
    port: int = 0,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer bound strictly to loopback by default."""
    return StudioHTTPServer((host, int(port)), StudioRequestHandler, context)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run local Bilibili Auto Publisher visual studio server."
    )
    parser.add_argument("pack_dir", help="Path to content pack directory")
    parser.add_argument("--profile", default=None, help="Profile name or JSON path")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=18765, help="Bind port (default 18765)")
    parser.add_argument("--title-main", default=None, help="Primary fused title")
    parser.add_argument(
        "--title-alt", action="append", default=[], help="Alternative fused title (repeatable)"
    )
    parser.add_argument("--titles-json", default=None, help="JSON array string of fused titles")
    parser.add_argument("--topic", default=None, help="Manual topic override")
    parser.add_argument("--offline", action="store_true", help="Skip online Bilibili preflight")
    args = parser.parse_args(argv)

    fused: list[str] = []
    if args.titles_json:
        loaded = json.loads(args.titles_json)
        if isinstance(loaded, list):
            fused.extend(str(x) for x in loaded if str(x).strip())
    if args.title_main:
        fused.insert(0, args.title_main)
    if args.title_alt:
        fused.extend(args.title_alt)

    profile = core.load_profile(args.profile)
    ctx = build_initial_context(
        pack_dir=Path(args.pack_dir),
        profile=profile,
        fused_titles=fused or None,
        manual_topic=args.topic,
        offline=args.offline,
    )
    httpd = create_studio_server(ctx, host=args.host, port=args.port)
    actual_host, actual_port = httpd.server_address[:2]
    print(f"Bilibili Studio listening on http://{actual_host}:{actual_port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
