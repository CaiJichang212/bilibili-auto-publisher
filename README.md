# Bilibili Auto Publisher

A zero-dependency (pure Python 3.10+ stdlib) Antigravity plugin for Bilibili Creator Studio publishing. It pairs Agent-driven **35–55 char semantic title fusion** with a local **Visual Preview Studio** (dual `16:9`/`4:3` cover review, `22% × 28%` duration safe-zone overlay, `1+9` activity topic binding, `5m–15d` scheduling via `biliup upload --submit web`, SSE streaming publish, and full readback verification).

---

## Visual Preview Studio

### Media Review, Dual Covers & Semantic Title Fusion
![Visual Preview Studio — Media Review, Dual Covers & Semantic Title Fusion](assets/工作台1.png)

### 1+9 Tag Matrix, Scheduling & 4-Step Streaming Publish Dashboard
![Visual Preview Studio — 1+9 Tag Matrix, Scheduling & 4-Step Streaming Publish Dashboard](assets/工作台2.png)

---

## Architecture & Directory Layout

```text
bilibili-auto-publisher/
├── plugin.json                              # Antigravity plugin manifest
├── assets/
│   ├── logo.svg                             # High-contrast transparent 256×256 SVG icon
│   ├── 工作台1.png                          # Studio screenshot: media review, dual covers & title fusion
│   └── 工作台2.png                          # Studio screenshot: 1+9 tags, scheduling & publish readback dashboard
├── bin/bili-publish                         # Pure-stdlib CLI entrypoint (inspect / preview / publish / verify)
├── profiles/vibe-coding-ganhuo.json         # Built-in column template (merges ~/.bilibili/profiles/*.json)
├── skills/bilibili-auto-publisher/
│   ├── SKILL.md                             # 4-step Agent workflow
│   ├── scripts/
│   │   ├── core.py                          # Asset scanning, markdown parsing, title gate & schedule checks
│   │   ├── bili_api.py                      # Bilibili API client, topic scoring, biliup upload runner & verify
│   │   ├── server.py                        # Local http.server + SSE streaming preview/publish backend
│   │   └── web/index.html                   # Single-page visual review & publish studio
│   └── references/api-and-title-spec.md     # L3 reference: title spec, API contract & error codes
├── tests/test_publisher.py                  # 100% offline stdlib unittest suite
├── README.md
├── LICENSE
└── .gitignore
```

### Zero-Dependency Design
- **Runtime**: Pure Python 3.10+ standard library (`http.server`, `urllib.request`, `json`, `subprocess`, `unittest`, etc.) — no `pip install` or virtual environment required.
- **Upload Engine**: Delegates chunked video upload & `x/vu/web/add/v3` submission to top-level `biliup upload --submit web` (avoiding `biliup 1.5.1`'s legacy `≥4h` block in `biliup video precheck/publish`).
- **Credentials**: Kept strictly outside the repo at `~/.bilibili/cookies.json`.

---

## Workspace Symlink Installation (`Gemini创造`)

Mount this plugin **only** into the `Gemini创造` workspace (do not pollute global `~/.gemini` or `~/.agents`):

```bash
mkdir -p "/Users/lzc/Pictures/Gemini创造/.agents/plugins" \
         "/Users/lzc/Pictures/Gemini创造/.agents/skills"

ln -sfn "/Users/lzc/TNTprojectZ/AprojectZ/plugins/bilibili-auto-publisher" \
        "/Users/lzc/Pictures/Gemini创造/.agents/plugins/bilibili-auto-publisher"

ln -sfn "/Users/lzc/TNTprojectZ/AprojectZ/plugins/bilibili-auto-publisher/skills/bilibili-auto-publisher" \
        "/Users/lzc/Pictures/Gemini创造/.agents/skills/bilibili-auto-publisher"
```

---

## CLI Commands

```bash
# 1. Inspect an asset pack (read-only)
bin/bili-publish inspect "<pack_dir>" --json

# 2. Launch local visual preview studio with 3 Agent-fused titles (read-only)
bin/bili-publish preview "<pack_dir>" \
  --port 18765 --daemon --open --json \
  --title-main "<主推标题>" \
  --title-alt "<备选标题1>" \
  --title-alt "<备选标题2>"

# 3. Publish via CLI (requires explicit --now or --at <time> --yes)
bin/bili-publish publish "<pack_dir>" --at "2026-12-22 18:00" --yes

# 4. Verify live readback status by BV ID or pack directory
bin/bili-publish verify "<bvid_or_pack_dir>" --json
```

---

## Web Studio Features

- **Media & Dual Cover Review**: Inline `.mp4` playback with HTTP `Range` (`206 Partial Content`) seeking, side-by-side `16:9` & `4:3` cover inspection, local cover re-upload, and a toggleable **bottom-right `22% × 28%` duration badge safe-zone overlay**.
- **Semantic Title Ruler**: Live `18~22` char first-screen hook marker, `35~55` optimal length indicator (`≤80` hard cap), keyword-stuffing detection, and one-click switching between 3 fused titles and 3 raw `.md` titles.
- **1+9 Tags & Live Activity Matching**: Fetches live `topic/type` and `topic/search` activities, prioritizes `mission_id > 0` official reward topics, and manages 9 deduplicated custom tags.
- **Full `Vibe Coding干货` Controls**: Partition (`tid: 231` / `human_type2: 1011`), AI generation declaration (`neutral_mark`), self-made no-reprint, Dolby + Hi-Res audio, season selector (`9847713 / 11064112`), and per-video commerce (`adorder_id: 929388965213737000`) toggle.
- **Safety Guardrails**: `5m ~ 15d` schedule validation, mandatory double-confirmation modal when **视频带货 + 定时发布** are both active, auto-saved `.bili_publish_draft.json`, and duplicate-upload protection via `.bili_publish_receipt.json`.
- **SSE Streaming Publish & Readback**: Streams real-time progress across 4 steps (`upload_cover_43` → `submit_archive` → `add_season` → `verify_readback`) and renders a full post-publish verification table.

---

## Running Tests

Run the 100% offline stdlib test suite:

```bash
python3 -m unittest discover -s /Users/lzc/TNTprojectZ/AprojectZ/plugins/bilibili-auto-publisher/tests -v
```
