#!/usr/bin/env python3
"""Offline unit test suite for bilibili-auto-publisher (pure Python 3.10+ stdlib)."""

from __future__ import annotations

import base64
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PLUGIN_ROOT / "skills" / "bilibili-auto-publisher" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def make_minimal_png(width: int = 1920, height: int = 1080) -> bytes:
    """Create a minimal valid PNG header with IHDR + IEND chunks."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + ihdr_crc
    iend = b"\x00\x00\x00\x00IEND\xaeB`\x82"
    return sig + ihdr + iend


def make_minimal_jpeg(width: int = 1200, height: int = 900) -> bytes:
    """Create a minimal valid JPEG header with SOI + SOF0 + EOI."""
    soi = b"\xff\xd8"
    sof0_payload = struct.pack(">BHHB", 8, height, width, 1) + b"\x01\x11\x00"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    eoi = b"\xff\xd9"
    return soi + sof0 + eoi


SAMPLE_BILI_MD = """# B站发布文案

### 一、标题备选
- **主推标题**：Antigravity弹窗点到手软？原生沙箱权限隔离实战拆解
- **备选A**：不装虚拟机也能防删库！Antigravity三层权限防线详解
- **备选B**：AI编程别无脑开Turbo权限，本机与远程智能体安全配置指南

### 二、标签（10个）
`Antigravity` `AI编程` `Vibe Coding` `沙箱隔离` `Agent安全` `Gemini` `权限管理` `开发工具` `程序员` `效率工具`

### 三、视频简介
Antigravity 终于上线了原生终端沙箱与细粒度权限管理体系，这期视频带你从零拆解本机与远程 Agent 的三层安全防线。

本期内容涵盖：
1. 三层沙箱隔离机制与常见误操作防护
2. 本机与远程智能体的权限配置口诀
3. 实战演示如何告别频繁弹窗又不怕删库

> 以上文案由自动助手生成，发布前请核对。
> 版权声明：原创内容禁止转载。
"""


def create_mock_pack(base_dir: Path) -> Path:
    """Create a temporary video pack directory with synthetic assets."""
    pack_dir = base_dir / "2026-12-20-TestPack"
    pack_dir.mkdir(parents=True, exist_ok=True)
    (pack_dir / "demo_video.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"A" * 2048)
    (pack_dir / "cover_16x9.png").write_bytes(make_minimal_png(1920, 1080))
    (pack_dir / "cover_4x3.jpg").write_bytes(make_minimal_jpeg(1200, 900))
    (pack_dir / "Antigravity-B站发布文案.md").write_text(SAMPLE_BILI_MD, encoding="utf-8")
    return pack_dir


def create_mock_cookie_file(base_dir: Path) -> Path:
    """Create a synthetic cookies.json file matching biliup schema."""
    cookie_path = base_dir / "cookies.json"
    payload = {
        "cookie_info": {
            "cookies": [
                {"name": "SESSDATA", "value": "mock_sessdata_token"},
                {"name": "bili_jct", "value": "mock_csrf_jct"},
                {"name": "DedeUserID", "value": "12345678"},
            ]
        }
    }
    cookie_path.write_text(json.dumps(payload), encoding="utf-8")
    return cookie_path


def http_request_json(
    url: str,
    method: str = "GET",
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict, dict[str, str]]:
    """Perform an HTTP request against the local test server and decode JSON."""
    req_headers = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"raw": raw}
        return exc.code, body, dict(exc.headers.items())


class TestCoreModule(unittest.TestCase):
    """Tests for skills/bilibili-auto-publisher/scripts/core.py."""

    @classmethod
    def setUpClass(cls) -> None:
        import core  # type: ignore

        cls.core = core

    def test_parse_bili_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "test-B站发布文案.md"
            md_path.write_text(SAMPLE_BILI_MD, encoding="utf-8")
            parsed = self.core.parse_bili_markdown(md_path)

            self.assertEqual(len(parsed["titles_raw"]), 3)
            self.assertIn("Antigravity弹窗点到手软", parsed["titles_raw"][0])
            self.assertEqual(len(parsed["custom_tags"]), 10)
            self.assertEqual(parsed["custom_tags"][0], "Antigravity")
            self.assertEqual(parsed["custom_tags"][-1], "效率工具")
            self.assertNotIn("以上文案由自动助手生成", parsed["desc"])
            self.assertNotIn("版权声明：原创内容禁止转载", parsed["desc"])
            self.assertIn("三层沙箱隔离机制", parsed["desc"])
            self.assertTrue(parsed["dynamic"].startswith("Antigravity 终于上线了原生终端沙箱"))
            self.assertNotIn("\n\n", parsed["dynamic"])

    def test_find_assets_and_inspect_image_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = create_mock_pack(Path(tmp))
            assets = self.core.find_assets(pack_dir)

            self.assertEqual(assets["video"].name, "demo_video.mp4")
            self.assertEqual(assets["cover_16x9"].name, "cover_16x9.png")
            self.assertEqual(assets["cover_4x3"].name, "cover_4x3.jpg")
            self.assertEqual(assets["markdown"].name, "Antigravity-B站发布文案.md")
            self.assertEqual(assets["cover_16x9_info"]["width"], 1920)
            self.assertEqual(assets["cover_16x9_info"]["height"], 1080)
            self.assertEqual(assets["cover_4x3_info"]["width"], 1200)
            self.assertEqual(assets["cover_4x3_info"]["height"], 900)

            png_info = self.core.inspect_image_info(assets["cover_16x9"])
            jpg_info = self.core.inspect_image_info(assets["cover_4x3"])
            self.assertEqual((png_info["width"], png_info["height"]), (1920, 1080))
            self.assertEqual((jpg_info["width"], jpg_info["height"]), (1200, 900))

            # Missing asset raises FileNotFoundError
            empty_dir = Path(tmp) / "empty_pack"
            empty_dir.mkdir()
            with self.assertRaises(FileNotFoundError):
                self.core.find_assets(empty_dir)

    def test_analyze_title_boundaries_and_stuffing(self) -> None:
        # Empty
        res_empty = self.core.analyze_title("   ")
        self.assertEqual(res_empty["status"], "empty")
        self.assertFalse(res_empty["valid"])

        # Short (<35)
        res_short = self.core.analyze_title("Antigravity沙箱权限拆解")
        self.assertEqual(res_short["status"], "short")
        self.assertTrue(res_short["valid"])

        # Optimal (35..55) with punctuation break inside 15..24
        optimal_title = "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线与本机远程实战口诀"
        self.assertTrue(35 <= len(optimal_title) <= 55)
        res_opt = self.core.analyze_title(optimal_title)
        self.assertEqual(res_opt["status"], "optimal")
        self.assertTrue(res_opt["valid"])
        self.assertEqual(res_opt["hook_range"], [18, 22])
        self.assertTrue(res_opt["hook_has_break"])
        self.assertEqual(res_opt["hook_preview"] + res_opt["tail_preview"], optimal_title)
        self.assertTrue(res_opt["hook_preview"].endswith("？"))

        # No punctuation break in 15..24 -> fallback at index 20
        no_punct = "这是一个完全没有任何标点符号的连续中文技术演示标题用来验证默认二十分界点行为"
        res_np = self.core.analyze_title(no_punct)
        self.assertFalse(res_np["hook_has_break"])
        self.assertEqual(res_np["hook_boundary_idx"], 20)
        self.assertEqual(len(res_np["hook_preview"]), 20)

        # Long (56..80)
        long_title = "Antigravity弹窗点到手软？" + "全面拆解三层原生终端沙箱隔离机制与本机远程智能体权限管理实战避坑指南合集演示版本"
        self.assertTrue(56 <= len(long_title) <= 80)
        res_long = self.core.analyze_title(long_title)
        self.assertEqual(res_long["status"], "long")
        self.assertTrue(res_long["valid"])

        # Over limit (>80)
        over_title = "A" * 81
        res_over = self.core.analyze_title(over_title)
        self.assertEqual(res_over["status"], "over_limit")
        self.assertFalse(res_over["valid"])

        # Keyword stuffing: multi-pipe
        pipe_title = "Antigravity沙箱｜权限管理｜AI编程｜效率神器全面拆解教程指南"
        res_pipe = self.core.analyze_title(pipe_title)
        self.assertEqual(res_pipe["status"], "stuffing_warn")
        self.assertTrue(res_pipe["valid"])
        self.assertTrue(len(res_pipe["stuffing_reasons"]) >= 1)

        # Keyword stuffing: repeated 3+ char token >= 3 times
        repeat_title = "Antigravity教程Antigravity配置Antigravity实战全面拆解"
        res_rep = self.core.analyze_title(repeat_title)
        self.assertEqual(res_rep["status"], "stuffing_warn")
        self.assertTrue(len(res_rep["stuffing_reasons"]) >= 1)

    def test_heuristic_fuse_titles(self) -> None:
        raw_titles = [
            "Antigravity弹窗点到手软？原生沙箱权限隔离实战拆解",
            "不装虚拟机也能防删库！Antigravity三层权限防线详解",
            "AI编程别无脑开Turbo权限，本机与远程智能体安全配置指南",
        ]
        tags = ["Antigravity", "AI编程", "Vibe Coding", "沙箱隔离", "Agent安全"]
        fused = self.core.heuristic_fuse_titles(raw_titles, tags)

        self.assertEqual(len(fused), 3)
        self.assertEqual(len(set(fused)), 3, "Fused titles must be 3 distinct candidates")
        for candidate in fused:
            self.assertTrue(35 <= len(candidate) <= 55, f"Out of 35..55 range ({len(candidate)}): {candidate}")
            self.assertLess(candidate.count("｜") + candidate.count("|"), 2, f"Multi-pipe stuffing: {candidate}")

    def test_validate_schedule_time(self) -> None:
        now_ts = 1_766_300_000

        # Immediate
        imm = self.core.validate_schedule_time(None, now_ts=now_ts)
        self.assertEqual(imm["mode"], "immediate")
        self.assertTrue(imm["valid"])
        self.assertIsNone(imm["dtime"])

        # <5 minutes rejected
        too_soon = self.core.validate_schedule_time(now_ts + 240, now_ts=now_ts)
        self.assertEqual(too_soon["mode"], "scheduled")
        self.assertFalse(too_soon["valid"])
        self.assertIsNotNone(too_soon["error"])

        # 6 minutes accepted
        six_min = self.core.validate_schedule_time(now_ts + 360, now_ts=now_ts)
        self.assertEqual(six_min["mode"], "scheduled")
        self.assertTrue(six_min["valid"])
        self.assertEqual(six_min["dtime"], now_ts + 360)

        # 2 hours accepted (proves no legacy 4-hour block!)
        two_hours = self.core.validate_schedule_time(now_ts + 7200, now_ts=now_ts)
        self.assertEqual(two_hours["mode"], "scheduled")
        self.assertTrue(two_hours["valid"])
        self.assertEqual(two_hours["dtime"], now_ts + 7200)

        # >15 days rejected
        too_far = self.core.validate_schedule_time(now_ts + 15 * 86400 + 60, now_ts=now_ts)
        self.assertEqual(too_far["mode"], "scheduled")
        self.assertFalse(too_far["valid"])
        self.assertIsNotNone(too_far["error"])

    def test_check_adorder_schedule_guard(self) -> None:
        g1 = self.core.check_adorder_schedule_guard(True, 1_766_400_000, confirmed=False)
        self.assertTrue(g1["requires_double_confirm"])
        self.assertFalse(g1["confirmed"])
        self.assertTrue(g1["warning"])

        g2 = self.core.check_adorder_schedule_guard(True, 1_766_400_000, confirmed=True)
        self.assertTrue(g2["requires_double_confirm"])
        self.assertTrue(g2["confirmed"])

        g3 = self.core.check_adorder_schedule_guard(False, 1_766_400_000, confirmed=False)
        self.assertFalse(g3["requires_double_confirm"])
        self.assertTrue(g3["confirmed"])

        g4 = self.core.check_adorder_schedule_guard(True, None, confirmed=False)
        self.assertFalse(g4["requires_double_confirm"])
        self.assertTrue(g4["confirmed"])

    def test_compose_tags_and_validate_submission_meta(self) -> None:
        topic = {"topic_id": 1001, "name": "AI无限竞技场", "mission_id": 404999}
        custom = [
            "ai无限竞技场",  # duplicate of topic (case-insensitive)
            "Antigravity",
            "antigravity",  # case-insensitive duplicate
            "Vibe Coding",
            "AI编程",
            "沙箱隔离",
            "权限管理",
            "Agent",
            "Gemini",
            "效率工具",
            "程序员",
            "ExtraTag11",  # should be truncated after 1+9=10
        ]
        tags = self.core.compose_tags(topic, custom)
        self.assertEqual(len(tags), 10)
        self.assertEqual(tags[0], "AI无限竞技场")
        self.assertEqual(len({t.lower() for t in tags}), 10)
        self.assertNotIn("ExtraTag11", tags)

        # Valid submission
        errs_ok = self.core.validate_submission_meta(
            "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战",
            tags,
            "正常简介内容",
        )
        self.assertEqual(errs_ok, [])

        # Invalid submission
        errs_bad = self.core.validate_submission_meta(
            "X" * 81,
            [f"tag{i}" for i in range(11)] + ["A" * 21],
            "D" * 2001,
        )
        self.assertGreaterEqual(len(errs_bad), 3)

    def test_load_profile_merge_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home_bili = Path(tmp) / ".bilibili"
            override_dir = home_bili / "profiles"
            override_dir.mkdir(parents=True)
            override_payload = {
                "limit": 4,
                "season_id": 1234567,
                "notes": {"custom_note": "from_override"},
            }
            (override_dir / "vibe-coding-ganhuo.json").write_text(
                json.dumps(override_payload, ensure_ascii=False),
                encoding="utf-8",
            )

            merged = self.core.load_profile("vibe-coding-ganhuo", home_bili_dir=home_bili)
            self.assertEqual(merged["profile_name"], "Vibe Coding干货")
            self.assertEqual(merged["tid"], 231)
            self.assertEqual(merged["human_type2"], 1011)
            self.assertEqual(merged["limit"], 4)
            self.assertEqual(merged["season_id"], 1234567)
            self.assertEqual(merged["section_id"], 11064112)
            self.assertEqual(merged["notes"]["custom_note"], "from_override")
            self.assertIn("schedule", merged["notes"])

    def test_draft_and_receipt_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp)
            self.assertIsNone(self.core.load_draft(pack_dir))
            self.assertIsNone(self.core.load_receipt(pack_dir))

            draft_data = {"title": "测试草稿标题", "custom_tags": ["AI", "沙箱"]}
            draft_path = self.core.save_draft(pack_dir, draft_data)
            self.assertTrue(draft_path.exists())
            self.assertEqual(self.core.load_draft(pack_dir)["title"], "测试草稿标题")

            receipt_data = {"bvid": "BV1xx411c7mD", "aid": 123456, "cid": 654321}
            receipt_path = self.core.save_receipt(pack_dir, receipt_data)
            self.assertTrue(receipt_path.exists())
            self.assertEqual(self.core.load_receipt(pack_dir)["bvid"], "BV1xx411c7mD")

    def test_clamp_dynamic_and_markdown_unescape_and_validation(self) -> None:
        long_para = (
            "2026 年 12 月 21 日，OpenAI 突然甩出受邀制前沿项目 Voyager 与首发王牌模型 GPT-Ada："
            "仅凭书面规格手搓 64 位 RISC-V 处理器并启动 Linux、重写 GPU 内核最高砍掉 72% 算力硬件账单、"
            "70 个并发智能体两天写出 37.5 万行零依赖 Safe Rust 引擎！但它为什么触及网络安全最高临界警报？"
            "个人订阅用户到底能不能用？系统卡第 51 页疯传的“神秘新模型泄密”又是怎么回事？"
            "一条视频基于一手官方文档与社区讨论给你彻底讲透！"
        )
        self.assertGreater(len(long_para), self.core.MAX_DYNAMIC_LENGTH)
        clamped = self.core.clamp_dynamic_text(long_para)
        self.assertLessEqual(len(clamped), self.core.MAX_DYNAMIC_LENGTH)
        self.assertTrue(clamped.endswith("怎么回事？"))

        with tempfile.TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "long-B站发布文案.md"
            md_text = (
                "# B站发布文案\n\n"
                "### 一、标题\n"
                "- **主推标题**：测试长动态截断与美元符号反转义能力验证标题示例\n\n"
                "### 二、标签\n"
                "`OpenAI` `GPT-Ada`\n\n"
                "### 三、视频简介\n"
                f"{long_para}\n\n"
                r"定价约 \$8 / \$40 每百万 Token。"
                "\n"
            )
            md_path.write_text(md_text, encoding="utf-8")
            parsed = self.core.parse_bili_markdown(md_path)
            self.assertLessEqual(len(parsed["dynamic"]), self.core.MAX_DYNAMIC_LENGTH)
            self.assertIn("$8 / $40", parsed["desc"])
            self.assertNotIn(r"\$8", parsed["desc"])

        # Backwards-compatible 3-arg call still passes
        self.assertEqual(
            self.core.validate_submission_meta("合法标题内容测试", ["OpenAI"], "合法简介"),
            [],
        )
        # 4-arg call rejects dynamic > 233 chars
        dyn_errs = self.core.validate_submission_meta(
            "合法标题内容测试",
            ["OpenAI"],
            "合法简介",
            "动" * (self.core.MAX_DYNAMIC_LENGTH + 1),
        )
        self.assertTrue(any("233" in e for e in dyn_errs))


class TestBiliApiModule(unittest.TestCase):
    """Tests for skills/bilibili-auto-publisher/scripts/bili_api.py."""

    @classmethod
    def setUpClass(cls) -> None:
        import bili_api  # type: ignore
        import core  # type: ignore

        cls.bili_api = bili_api
        cls.core = core

    def test_parse_biliup_json_output_with_rust_logs(self) -> None:
        noisy_stdout = (
            "2026-12-21 17:49:44  INFO biliup_cli::uploader: user: 12345678\n"
            "2026-12-21 17:49:45  INFO biliup_cli::uploader: uploading cover...\n"
            '{"code": 0, "data": {"bvid": "BV1test12345", "aid": 998877}}\n'
        )
        parsed = self.bili_api.parse_biliup_json_output(noisy_stdout)
        self.assertEqual(parsed["code"], 0)
        self.assertEqual(parsed["data"]["bvid"], "BV1test12345")

    def test_score_topic_and_rank_topics(self) -> None:
        content_text = "Antigravity AI编程 沙箱 权限管理 Vibe Coding Agent 科技开发工具"
        candidates = [
            {
                "topic_id": 101,
                "name": "搞笑鬼畜配音大赛",
                "mission_id": 9001,
                "description": "影视鬼畜泛娱乐活动",
            },
            {
                "topic_id": 202,
                "name": "AI无限竞技场",
                "mission_id": 405001,
                "description": "AI编程 Agent 科技前沿开源开发分享",
            },
            {
                "topic_id": 303,
                "name": "AI编程日常",
                "mission_id": 0,
                "description": "普通AI开发话题",
            },
        ]
        s_ent = self.bili_api.score_topic(candidates[0], content_text)
        s_act = self.bili_api.score_topic(candidates[1], content_text)
        s_plain = self.bili_api.score_topic(candidates[2], content_text)

        self.assertGreater(s_act, s_plain, "mission_id > 0 activity should outrank plain topic")
        self.assertGreater(s_plain, s_ent, "tech topic should outrank penalized entertainment noise")

        selected, ranked = self.bili_api.rank_topics(candidates, content_text)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["topic_id"], 202)
        self.assertTrue(selected["is_activity"])
        self.assertEqual(ranked[0]["topic_id"], 202)
        self.assertFalse(ranked[1]["is_activity"] and ranked[1]["topic_id"] == 303)

    def test_build_biliup_upload_command_top_level_and_toggles(self) -> None:
        profile = self.core.load_profile("vibe-coding-ganhuo")
        cookie_path = Path("/tmp/mock_cookies.json")
        video_path = Path("/tmp/demo.mp4")
        cover_16x9 = Path("/tmp/cover_16x9.png")
        cover43_url = "https://archive.biliimg.com/bfs/archive/mock43.jpg"

        # Case 1: AI declaration ON, adorder ON, scheduled dtime, mission_id
        sub_on = {
            "title": "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战",
            "desc": "测试简介",
            "dynamic": "测试动态",
            "tags": ["AI无限竞技场", "Antigravity", "AI编程"],
            "tid": 231,
            "human_type2": 1011,
            "copyright": 1,
            "no_reprint": 1,
            "dolby": 1,
            "hires": 1,
            "ai_declaration_enabled": True,
            "neutral_mark": profile["neutral_mark"],
            "selected_topic": {"topic_id": 555666, "name": "AI无限竞技场", "mission_id": 405001},
            "adorder_enabled": True,
            "adorder_id": 929388965213737000,
            "adorder_type": 2,
            "dtime": 1_766_500_000,
        }
        cmd_on, extra_on = self.bili_api.build_biliup_upload_command(
            cookie_path, video_path, cover_16x9, cover43_url, sub_on, profile
        )

        self.assertIn("upload", cmd_on)
        self.assertNotIn("--quiet", cmd_on, "Top-level upload must not pass --quiet so BV logs remain visible")
        self.assertIn("--submit", cmd_on)
        self.assertEqual(cmd_on[cmd_on.index("--submit") + 1], "web")
        # Must NEVER invoke legacy video precheck/publish subcommands
        self.assertNotIn("precheck", cmd_on)
        self.assertNotIn("publish", cmd_on)
        self.assertIn("--mission-id", cmd_on)
        self.assertEqual(cmd_on[cmd_on.index("--mission-id") + 1], "405001")
        self.assertIn("--dtime", cmd_on)
        self.assertEqual(cmd_on[cmd_on.index("--dtime") + 1], "1766500000")

        self.assertEqual(extra_on["cover43"], cover43_url)
        self.assertEqual(extra_on["human_type2"], 1011)
        self.assertEqual(extra_on["topic_id"], 555666)
        self.assertEqual(extra_on["creation_statement"], {"id": 1})
        self.assertNotIn("neutral_mark", extra_on)
        self.assertEqual(extra_on["adorder_id"], 929388965213737000)

        # Case 2: AI declaration OFF, adorder OFF, immediate (no dtime)
        sub_off = dict(sub_on)
        sub_off["ai_declaration_enabled"] = False
        sub_off["adorder_enabled"] = False
        sub_off["dtime"] = None
        cmd_off, extra_off = self.bili_api.build_biliup_upload_command(
            cookie_path, video_path, cover_16x9, cover43_url, sub_off, profile
        )
        self.assertNotIn("--quiet", cmd_off)
        self.assertNotIn("--dtime", cmd_off)
        self.assertNotIn("creation_statement", extra_off)
        self.assertNotIn("neutral_mark", extra_off)
        self.assertNotIn("adorder_id", extra_off)
        self.assertNotIn("adorder_type", extra_off)

    def test_execute_publish_pipeline_events_and_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pack_dir = create_mock_pack(tmp_path)
            cookie_path = create_mock_cookie_file(tmp_path)
            profile = self.core.load_profile("vibe-coding-ganhuo")
            future_dtime = int(time.time()) + 3600

            def fake_cmd_runner(cmd: list[str]) -> subprocess.CompletedProcess:
                if "upload-cover" in cmd:
                    out = (
                        "2026-12-21 18:00:00 INFO biliup_cli: uploading\n"
                        '{"code": 0, "data": {"cover_url": "https://archive.biliimg.com/bfs/archive/c43.jpg"}}\n'
                    )
                    return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
                if "upload" in cmd:
                    out = (
                        "2026-12-21 18:00:01 INFO biliup_cli: done\n"
                        '{"code": 0, "data": {"bvid": "BV1MockUnitTest", "aid": 11223344, "cid": 55667788}}\n'
                    )
                    return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
                raise AssertionError(f"Unexpected command: {cmd}")

            def fake_http_fn(url: str, method: str = "GET", headers=None, data=None, timeout: int = 15) -> dict:
                if "episodes/add" in url:
                    return {"code": 0, "message": "0", "data": {}}
                if "archive/view" in url:
                    return {
                        "code": 0,
                        "data": {
                            "archive": {
                                "bvid": "BV1MockUnitTest",
                                "aid": 11223344,
                                "title": "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战",
                                "tid": 231,
                                "state": -30,
                                "cover": "https://archive.biliimg.com/bfs/archive/c169.jpg",
                                "cover43": "https://archive.biliimg.com/bfs/archive/c43.jpg",
                                "tag": "AI无限竞技场,Antigravity,AI编程",
                                "season_id": 9847713,
                                "dtime": future_dtime,
                                "mission_id": 405001,
                            },
                            "videos": [{"cid": 55667788}],
                            "in_season": True,
                        },
                    }
                if "player/wbi/v2" in url:
                    return {"code": 0, "data": {"guide_attention": []}}
                raise AssertionError(f"Unexpected URL: {url}")

            base_submission = {
                "title": "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战",
                "desc": "测试视频简介",
                "dynamic": "测试视频简介",
                "tags": ["AI无限竞技场", "Antigravity", "AI编程"],
                "tid": 231,
                "human_type2": 1011,
                "copyright": 1,
                "no_reprint": 1,
                "dolby": 1,
                "hires": 1,
                "ai_declaration_enabled": True,
                "creation_statement_id": 1,
                "neutral_mark": profile["neutral_mark"],
                "selected_topic": {"topic_id": 555666, "name": "AI无限竞技场", "mission_id": 405001},
                "season_enabled": True,
                "season_id": 9847713,
                "section_id": 11064112,
                "adorder_enabled": True,
                "adorder_id": 929388965213737000,
                "adorder_type": 2,
                "dtime": future_dtime,
                "adorder_schedule_confirmed": False,
            }

            # 1) Adorder + schedule without confirmation MUST raise ValueError
            with self.assertRaises(ValueError):
                self.bili_api.execute_publish_pipeline(
                    pack_dir,
                    base_submission,
                    profile,
                    cookie_path=cookie_path,
                    http_fn=fake_http_fn,
                    cmd_runner=fake_cmd_runner,
                )

            # 2) Confirmed submission executes 4 steps in order and writes receipt
            confirmed_sub = dict(base_submission, adorder_schedule_confirmed=True)
            events: list[dict] = []
            receipt = self.bili_api.execute_publish_pipeline(
                pack_dir,
                confirmed_sub,
                profile,
                cookie_path=cookie_path,
                on_event=events.append,
                http_fn=fake_http_fn,
                cmd_runner=fake_cmd_runner,
            )

            self.assertEqual(receipt["bvid"], "BV1MockUnitTest")
            self.assertTrue((pack_dir / self.core.RECEIPT_FILENAME).exists())

            done_step_keys = [
                e["key"] for e in events if e.get("event") == "step" and e.get("status") in ("done", "skipped")
            ]
            self.assertEqual(
                done_step_keys,
                ["upload_cover_43", "submit_archive", "add_season", "verify_readback"],
            )
            self.assertTrue(any(e.get("event") == "complete" for e in events))

            # 3) Duplicate receipt without force=True MUST raise FileExistsError
            with self.assertRaises(FileExistsError):
                self.bili_api.execute_publish_pipeline(
                    pack_dir,
                    confirmed_sub,
                    profile,
                    cookie_path=cookie_path,
                    http_fn=fake_http_fn,
                    cmd_runner=fake_cmd_runner,
                )

    def test_execute_publish_pipeline_tier2_log_regex_bvid(self) -> None:
        """Tier 2: JSON envelope omits bvid, stdout/stderr logs contain BV ID."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pack_dir = create_mock_pack(tmp_path)
            cookie_path = create_mock_cookie_file(tmp_path)
            profile = self.core.load_profile("vibe-coding-ganhuo")
            title = "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战"

            def fake_cmd_runner(cmd: list[str]) -> subprocess.CompletedProcess:
                if "upload-cover" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='{"code": 0, "data": {"cover_url": "https://archive.biliimg.com/bfs/archive/c43.jpg"}}\n',
                        stderr="",
                    )
                if "upload" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='{"success": true, "data": {"action": "upload", "uploaded_videos_count": 1}}\n',
                        stderr="2026-12-21 18:10:00 INFO biliup: 投稿成功 https://www.bilibili.com/video/BV1LogMatch1\n",
                    )
                raise AssertionError(f"Unexpected command: {cmd}")

            def fake_http_fn(url: str, method: str = "GET", headers=None, data=None, timeout: int = 15) -> dict:
                if "episodes/add" in url:
                    return {"code": 0, "message": "0", "data": {}}
                if "archive/view" in url:
                    return {
                        "code": 0,
                        "data": {
                            "archive": {
                                "bvid": "BV1LogMatch1",
                                "aid": 22334455,
                                "title": title,
                                "tid": 231,
                                "state": -30,
                                "cover43": "https://archive.biliimg.com/bfs/archive/c43.jpg",
                                "tag": "AI无限竞技场,Antigravity",
                                "season_id": None,
                            },
                            "videos": [{"cid": 66778899}],
                            "in_season": True,
                        },
                    }
                if "player/wbi/v2" in url:
                    return {"code": 0, "data": {"guide_attention": []}}
                raise AssertionError(f"Unexpected URL: {url}")

            submission = {
                "title": title,
                "desc": "测试简介",
                "dynamic": "测试简介",
                "tags": ["AI无限竞技场", "Antigravity"],
                "tid": 231,
                "human_type2": 1011,
                "copyright": 1,
                "no_reprint": 1,
                "dolby": 1,
                "hires": 1,
                "ai_declaration_enabled": True,
                "creation_statement_id": 1,
                "neutral_mark": profile["neutral_mark"],
                "selected_topic": {"topic_id": 555666, "name": "AI无限竞技场", "mission_id": 405001},
                "season_enabled": True,
                "season_id": 9847713,
                "section_id": 11064112,
                "adorder_enabled": False,
                "dtime": None,
            }
            receipt = self.bili_api.execute_publish_pipeline(
                pack_dir,
                submission,
                profile,
                cookie_path=cookie_path,
                http_fn=fake_http_fn,
                cmd_runner=fake_cmd_runner,
            )
            self.assertEqual(receipt["bvid"], "BV1LogMatch1")
            self.assertEqual(receipt["aid"], 22334455)

    def test_execute_publish_pipeline_tier3_archives_api_fallback(self) -> None:
        """Tier 3: No BV in JSON/stdout/stderr; resolves via x/web/archives API."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pack_dir = create_mock_pack(tmp_path)
            cookie_path = create_mock_cookie_file(tmp_path)
            profile = self.core.load_profile("vibe-coding-ganhuo")
            title = "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战"
            now_ts = int(time.time())

            def fake_cmd_runner(cmd: list[str]) -> subprocess.CompletedProcess:
                if "upload-cover" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='{"code": 0, "data": {"cover_url": "https://archive.biliimg.com/bfs/archive/c43.jpg"}}\n',
                        stderr="",
                    )
                if "upload" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='{"success": true, "data": {"action": "upload", "video_paths_count": 1, "uploaded_videos_count": 1}}\n',
                        stderr="",
                    )
                raise AssertionError(f"Unexpected command: {cmd}")

            def fake_http_fn(url: str, method: str = "GET", headers=None, data=None, timeout: int = 15) -> dict:
                if "x/web/archives" in url:
                    return {
                        "code": 0,
                        "data": {
                            "arc_audits": [
                                {
                                    "Archive": {
                                        "bvid": "BV1ApiFallbk",
                                        "aid": 99887766,
                                        "title": title,
                                        "ctime": now_ts,
                                    }
                                }
                            ]
                        },
                    }
                if "episodes/add" in url:
                    return {"code": 0, "message": "0", "data": {}}
                if "archive/view" in url:
                    return {
                        "code": 0,
                        "data": {
                            "archive": {
                                "bvid": "BV1ApiFallbk",
                                "aid": 99887766,
                                "title": title,
                                "tid": 231,
                                "state": -30,
                                "cover43": "https://archive.biliimg.com/bfs/archive/c43.jpg",
                                "tag": "AI无限竞技场,Antigravity",
                                "season_id": None,
                            },
                            "videos": [{"cid": 77889900}],
                            "in_season": True,
                        },
                    }
                if "player/wbi/v2" in url:
                    return {"code": 0, "data": {"guide_attention": []}}
                raise AssertionError(f"Unexpected URL: {url}")

            submission = {
                "title": title,
                "desc": "测试简介",
                "dynamic": "测试简介",
                "tags": ["AI无限竞技场", "Antigravity"],
                "tid": 231,
                "human_type2": 1011,
                "copyright": 1,
                "no_reprint": 1,
                "dolby": 1,
                "hires": 1,
                "ai_declaration_enabled": True,
                "creation_statement_id": 1,
                "neutral_mark": profile["neutral_mark"],
                "selected_topic": {"topic_id": 555666, "name": "AI无限竞技场", "mission_id": 405001},
                "season_enabled": True,
                "season_id": 9847713,
                "section_id": 11064112,
                "adorder_enabled": False,
                "dtime": None,
            }
            receipt = self.bili_api.execute_publish_pipeline(
                pack_dir,
                submission,
                profile,
                cookie_path=cookie_path,
                http_fn=fake_http_fn,
                cmd_runner=fake_cmd_runner,
            )
            self.assertEqual(receipt["bvid"], "BV1ApiFallbk")
            self.assertEqual(receipt["aid"], 99887766)

    def test_verify_submission_real_archive_view_payload(self) -> None:
        """Real archive/view payload: season_id=None + in_season=True, dict human_type2, attrs, creation_statement."""
        with tempfile.TemporaryDirectory() as tmp:
            cookie_path = create_mock_cookie_file(Path(tmp))
            title = "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线+本机远程零翻车实战口诀"

            def fake_http_fn(url: str, method: str = "GET", headers=None, data=None, timeout: int = 15) -> dict:
                if "archive/view" in url:
                    return {
                        "code": 0,
                        "data": {
                            "archive": {
                                "bvid": "BV1t3UfzSESb",
                                "aid": 117823770726531,
                                "title": title,
                                "tid": 231,
                                "human_type2": {"id": 1011, "name": "人工智能"},
                                "state": -30,
                                "cover": "https://archive.biliimg.com/bfs/archive/c169.jpg",
                                "cover43": "https://archive.biliimg.com/bfs/archive/c43.jpg",
                                "tag": "B站AI无限竞技场,Google Antigravity,AI编程智能体",
                                "season_id": None,
                                "mission_id": 4070254,
                                "dtime": 1797848700,
                                "attrs": {"is_dolby": 1, "lossless_music": 1},
                                "creation_statement": {
                                    "id": 1,
                                    "content": "含AI生成内容",
                                },
                                "adorder_id": 929388965213737000,
                                "adorder_name": "带货计划",
                            },
                            "videos": [{"cid": 44641423184}],
                            "in_season": True,
                        },
                    }
                if "player/wbi/v2" in url:
                    return {"code": 0, "data": {"guide_attention": []}}
                raise AssertionError(f"Unexpected URL: {url}")

            expected = {
                "title": title,
                "cover43_url": "https://archive.biliimg.com/bfs/archive/c43.jpg",
                "tid": 231,
                "human_type2": 1011,
                "tags": ["B站AI无限竞技场", "Google Antigravity", "AI编程智能体"],
                "mission_id": 4070254,
                "ai_declaration_enabled": True,
                "creation_statement_id": 1,
                "dolby": 1,
                "hires": 1,
                "season_enabled": True,
                "season_id": 9847713,
                "adorder_enabled": True,
                "adorder_id": 929388965213737000,
                "dtime": 1797848700,
            }
            res = self.bili_api.verify_submission(
                cookie_path,
                "BV1t3UfzSESb",
                expected=expected,
                retries=1,
                retry_delay=0.0,
                http_fn=fake_http_fn,
            )
            self.assertTrue(res["in_season"])
            self.assertTrue(res["all_passed"], f"Expected all_passed=True, checks={res['checks']}")
            ai_chk = next(c for c in res["checks"] if c["key"] == "ai_declaration")
            self.assertEqual(ai_chk["status"], "pass")
            self.assertEqual(ai_chk["actual"], "含AI生成内容 (id=1)")

    def test_format_biliup_error_strips_ansi_and_surfaces_tail_error(self) -> None:
        noisy_stdout = (
            "\x1b[2m2026-12-22 09:53:25\x1b[0m \x1b[32m INFO\x1b[0m "
            "\x1b[2mbiliup_cli::uploader\x1b[0m\x1b[2m:\x1b[0m user: 绛洞云主\n"
            "\x1b[2m2026-12-22 09:53:27\x1b[0m \x1b[32m INFO\x1b[0m "
            "\x1b[2mbiliup_cli::uploader\x1b[0m\x1b[2m:\x1b[0m "
            "https://archive.biliimg.com/bfs/archive/7dfad84735aab8a9ed8b732924b48a43b1e53bda.jpg\n"
            "\x1b[2m2026-12-22 09:53:28\x1b[0m \x1b[31mERROR\x1b[0m "
            "biliup_cli::uploader: 投稿失败: code=21001 动态内容超出233字限制\n"
            '{"success": false, "error": {"code": "UPSTREAM_ERROR", "message": "code=21001 动态内容超出233字限制"}}\n'
        )
        formatted = self.bili_api.format_biliup_error(noisy_stdout, "")
        self.assertNotIn("\x1b[", formatted)
        self.assertNotIn("user: 绛洞云主", formatted)
        self.assertIn("21001", formatted)
        self.assertIn("233", formatted)

        # Also verify execute_publish_pipeline surfaces the clean error when upload returns rc=1
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pack_dir = create_mock_pack(tmp_path)
            cookie_path = create_mock_cookie_file(tmp_path)
            profile = self.core.load_profile("vibe-coding-ganhuo")

            def failing_runner(cmd: list[str]) -> subprocess.CompletedProcess:
                if "upload-cover" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='{"code": 0, "data": {"cover_url": "https://archive.biliimg.com/bfs/archive/c43.jpg"}}\n',
                        stderr="",
                    )
                return subprocess.CompletedProcess(cmd, 1, stdout=noisy_stdout, stderr="")

            submission = {
                "title": "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战",
                "desc": "测试简介",
                "dynamic": "测试动态",
                "tags": ["AI无限竞技场", "Antigravity"],
                "tid": 231,
                "human_type2": 1011,
                "copyright": 1,
                "no_reprint": 1,
                "dolby": 1,
                "hires": 1,
                "ai_declaration_enabled": True,
                "creation_statement_id": 1,
                "neutral_mark": profile["neutral_mark"],
                "season_enabled": False,
                "adorder_enabled": False,
                "dtime": None,
            }
            with self.assertRaises(RuntimeError) as ctx:
                self.bili_api.execute_publish_pipeline(
                    pack_dir,
                    submission,
                    profile,
                    cookie_path=cookie_path,
                    cmd_runner=failing_runner,
                )
            msg = str(ctx.exception)
            self.assertIn("21001", msg)
            self.assertNotIn("\x1b[", msg)
            self.assertNotIn("user: 绛洞云主", msg)


class TestStudioServerAndPackaging(unittest.TestCase):
    """Tests for server.py, web/index.html, bin/bili-publish, and plugin.json."""

    @classmethod
    def setUpClass(cls) -> None:
        import bili_api  # type: ignore
        import core  # type: ignore
        import server  # type: ignore

        cls.core = core
        cls.bili_api = bili_api
        cls.server_mod = server

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.pack_dir = create_mock_pack(self.tmp_path)
        self.profile = self.core.load_profile("vibe-coding-ganhuo")
        self.context = self.server_mod.build_initial_context(
            self.pack_dir,
            self.profile,
            offline=True,
        )
        self.httpd = self.server_mod.create_studio_server(self.context, host="127.0.0.1", port=0)
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self._tmp.cleanup()

    def test_index_html_contains_key_studio_controls(self) -> None:
        with urllib.request.urlopen(f"{self.base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
        for token in ("22%", "28%", "18~22", "adorder", "EventSource"):
            self.assertIn(token, html, f"Expected studio HTML to contain {token!r}")

        # Verify dual-column (1,3 | 2,4) + bottom full-width Card 5 layout
        left_idx = html.index('id="leftCol"')
        right_idx = html.index('id="rightCol"')
        dash_idx = html.index('id="publishDashboard"')
        self.assertTrue(left_idx < right_idx < dash_idx, "publishDashboard must appear after rightCol")

        left_html = html[left_idx:right_idx]
        right_html = html[right_idx:dash_idx]
        dash_html = html[dash_idx:]

        self.assertLess(left_html.index('id="cardMedia"'), left_html.index('id="cardTags"'))
        self.assertNotIn('id="publishDashboard"', left_html)

        self.assertLess(right_html.index('id="cardTitle"'), right_html.index('cardConfig"'))
        self.assertNotIn('id="publishDashboard"', right_html)

        # Verify narrow-viewport stepper @media rule comes AFTER base .step-item / .step-msg rules
        style_block = html[: html.index("</style>")]
        self.assertGreater(
            style_block.index("@media (max-width: 720px)"),
            style_block.index(".step-item.error .step-msg"),
            "Narrow stepper @media block must appear after base .step-item/.step-msg CSS rules",
        )

        for ctrl_id in (
            'id="stepperTrack"',
            'id="stepperFillBar"',
            'id="verifyAttentionList"',
            'id="verifyPassedGrid"',
            'id="togglePassedChecksBtn"',
            'id="saveDraftBtn"',
            'id="publishBtn"',
        ):
            self.assertIn(ctrl_id, dash_html, f"Expected publishDashboard to contain {ctrl_id}")

    def test_api_state_and_range_video_and_mutations(self) -> None:
        # GET /api/state
        status, state, _ = http_request_json(f"{self.base_url}/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(len(state["fused_titles"]), 3)
        self.assertEqual(len(state["raw_titles"]), 3)
        self.assertIn("custom_tags", state)
        self.assertIn("composed_tags", state)
        self.assertIn("config", state)
        self.assertIn("seasons", state)
        self.assertIn("guide_card", state)

        # GET /api/media/video with Range header -> 206 Partial Content
        req = urllib.request.Request(
            f"{self.base_url}/api/media/video",
            headers={"Range": "bytes=0-31"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 206)
            self.assertIn("Content-Range", resp.headers)
            self.assertTrue(resp.headers["Content-Range"].startswith("bytes 0-31/"))
            chunk = resp.read()
            self.assertEqual(len(chunk), 32)

        # POST /api/title/analyze
        status, analysis, _ = http_request_json(
            f"{self.base_url}/api/title/analyze",
            method="POST",
            payload={"title": "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线与实战口诀"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(analysis["status"], "optimal")
        self.assertTrue(analysis["valid"])

        # POST /api/draft
        status, draft_resp, _ = http_request_json(
            f"{self.base_url}/api/draft",
            method="POST",
            payload={"title": "自定义草稿保存测试标题内容长度达标验证通过示例", "desc": "新简介"},
        )
        self.assertEqual(status, 200)
        self.assertTrue((self.pack_dir / self.core.DRAFT_FILENAME).exists())

        # POST /api/cover/select (base64 PNG)
        custom_png_b64 = base64.b64encode(make_minimal_png(1600, 900)).decode("ascii")
        status, cover_resp, _ = http_request_json(
            f"{self.base_url}/api/cover/select",
            method="POST",
            payload={
                "slot": "16x9",
                "filename": "new_cover_16x9.png",
                "data_base64": custom_png_b64,
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(cover_resp.get("ok"))
        self.assertEqual(cover_resp["cover_info"]["width"], 1600)
        self.assertEqual(cover_resp["cover_info"]["height"], 900)

    def test_api_publish_adorder_guard_and_sse_stream(self) -> None:
        future_dtime = int(time.time()) + 3600
        payload = {
            "title": "Antigravity弹窗点到手软？拆透三层原生沙箱权限防线实战",
            "desc": "测试简介",
            "dynamic": "测试动态",
            "tags": ["AI无限竞技场", "Antigravity", "AI编程"],
            "tid": 231,
            "human_type2": 1011,
            "copyright": 1,
            "no_reprint": 1,
            "dolby": 1,
            "hires": 1,
            "ai_declaration_enabled": True,
            "neutral_mark": self.profile["neutral_mark"],
            "selected_topic": {"topic_id": 555666, "name": "AI无限竞技场", "mission_id": 405001},
            "season_enabled": True,
            "season_id": 9847713,
            "section_id": 11064112,
            "adorder_enabled": True,
            "adorder_id": 929388965213737000,
            "adorder_type": 2,
            "schedule_mode": "scheduled",
            "dtime": future_dtime,
            "adorder_schedule_confirmed": False,
        }

        # 1) Unconfirmed adorder + schedule -> HTTP 400
        status, body, _ = http_request_json(
            f"{self.base_url}/api/publish",
            method="POST",
            payload=payload,
        )
        self.assertEqual(status, 400)
        self.assertFalse(body.get("ok", True))

        # 1b) Dynamic > 233 chars -> HTTP 400 VALIDATION_ERROR
        over_dyn_payload = dict(payload, adorder_schedule_confirmed=True, dynamic="测" * 234)
        status_dyn, body_dyn, _ = http_request_json(
            f"{self.base_url}/api/publish",
            method="POST",
            payload=over_dyn_payload,
        )
        self.assertEqual(status_dyn, 400)
        self.assertEqual(body_dyn.get("code"), "VALIDATION_ERROR")
        self.assertIn("233", body_dyn.get("error", ""))

        # 2) Confirmed publish with mocked pipeline -> SSE streams step + complete
        def fake_pipeline(pack_dir, submission, profile, cookie_path=None, on_event=None, **kwargs):
            steps = [
                (1, "upload_cover_43", "上传 4:3 封面"),
                (2, "submit_archive", "视频与元数据投稿"),
                (3, "add_season", "未公开直入合集"),
                (4, "verify_readback", "回读核验"),
            ]
            for idx, key, msg in steps:
                if on_event:
                    on_event({"event": "step", "step": idx, "key": key, "status": "running", "message": msg})
                    on_event({"event": "step", "step": idx, "key": key, "status": "done", "message": msg})
            receipt = {"bvid": "BV1SseStreamTest", "aid": 10001, "cid": 20002, "checks": []}
            if on_event:
                on_event({"event": "complete", "receipt": receipt})
            return receipt

        confirmed_payload = dict(payload, adorder_schedule_confirmed=True)
        with mock.patch.object(self.bili_api, "execute_publish_pipeline", side_effect=fake_pipeline):
            status, pub_resp, _ = http_request_json(
                f"{self.base_url}/api/publish",
                method="POST",
                payload=confirmed_payload,
            )
            self.assertEqual(status, 200)
            self.assertTrue(pub_resp.get("ok"))
            job_id = pub_resp["job_id"]

            # Read SSE stream
            with urllib.request.urlopen(
                f"{self.base_url}/api/publish/stream?job_id={job_id}",
                timeout=5,
            ) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
                sse_text = resp.read().decode("utf-8")

        self.assertIn("upload_cover_43", sse_text)
        self.assertIn("verify_readback", sse_text)
        self.assertIn("BV1SseStreamTest", sse_text)
        self.assertIn("complete", sse_text)

    def test_plugin_manifest_and_assets_and_cli_executable(self) -> None:
        manifest_path = PLUGIN_ROOT / "plugin.json"
        self.assertTrue(manifest_path.exists(), "plugin.json must exist")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("name"), "bilibili-auto-publisher")
        self.assertEqual(manifest.get("logo"), "assets/logo.svg")
        self.assertTrue(manifest.get("displayName"))
        self.assertTrue(manifest.get("version"))
        self.assertTrue(manifest.get("description"))

        logo_path = PLUGIN_ROOT / manifest["logo"]
        self.assertTrue(logo_path.exists(), "assets/logo.svg must exist")
        svg_text = logo_path.read_text(encoding="utf-8")
        self.assertIn("<svg", svg_text)

        skill_path = PLUGIN_ROOT / "skills" / "bilibili-auto-publisher" / "SKILL.md"
        self.assertTrue(skill_path.exists(), "SKILL.md must exist")

        cli_path = PLUGIN_ROOT / "bin" / "bili-publish"
        self.assertTrue(cli_path.exists(), "bin/bili-publish must exist")
        mode = cli_path.stat().st_mode
        self.assertTrue(bool(mode & stat.S_IXUSR), "bin/bili-publish must be executable")

    def test_api_health_includes_pid_and_daemon_replaces_stale_pack_on_same_port(self) -> None:
        # 1. Verify /api/health returns service, pid, and pack_dir
        status, health, _ = http_request_json(f"{self.base_url}/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health.get("ok"))
        self.assertEqual(health.get("service"), "bilibili-auto-publisher")
        self.assertEqual(health.get("pid"), os.getpid())
        self.assertEqual(Path(health["pack_dir"]).resolve(), self.pack_dir.resolve())

        # 2. Spawn daemon on pack A, then switch to pack B on the exact same port
        import socket
        import subprocess

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        cli_path = str(PLUGIN_ROOT / "bin" / "bili-publish")
        pack_a = create_mock_pack(self.tmp_path / "pack-a")
        pack_b = create_mock_pack(self.tmp_path / "pack-b")

        try:
            r1 = subprocess.run(
                [sys.executable, cli_path, "preview", str(pack_a), "--daemon", "--offline", "--port", str(port), "--json"],
                capture_output=True,
                text=True,
                check=True,
                timeout=20,
            )
            d1 = json.loads(r1.stdout)
            self.assertTrue(d1.get("ok"))
            pid1 = d1["pid"]

            status1, h1, _ = http_request_json(f"http://127.0.0.1:{port}/api/health")
            self.assertEqual(status1, 200)
            self.assertEqual(h1["pid"], pid1)
            self.assertEqual(Path(h1["pack_dir"]).resolve(), pack_a.resolve())

            # Now launch pack_b on the same port without manually stopping pack_a
            r2 = subprocess.run(
                [sys.executable, cli_path, "preview", str(pack_b), "--daemon", "--offline", "--port", str(port), "--json"],
                capture_output=True,
                text=True,
                check=True,
                timeout=20,
            )
            d2 = json.loads(r2.stdout)
            self.assertTrue(d2.get("ok"))
            pid2 = d2["pid"]
            self.assertNotEqual(pid1, pid2)

            status2, h2, _ = http_request_json(f"http://127.0.0.1:{port}/api/health")
            self.assertEqual(status2, 200)
            self.assertEqual(h2["pid"], pid2)
            self.assertEqual(Path(h2["pack_dir"]).resolve(), pack_b.resolve())
        finally:
            subprocess.run(
                [sys.executable, cli_path, "preview", str(pack_b), "--stop", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            subprocess.run(
                [sys.executable, cli_path, "preview", str(pack_a), "--stop", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
            )


if __name__ == "__main__":
    unittest.main()
