---
name: bilibili-auto-publisher
description: >-
  Automate Bilibili Creator Studio video preflight, semantic title fusion (35-55 chars),
  local visual preview studio (16:9 + 4:3 dual cover review with 22%x28% duration safe-zone
  overlay, 1+9 activity topic binding, 5m-15d scheduling via biliup upload --submit web),
  SSE streaming publish, and archive/view + guide-card readback verification.
  Use when preparing, inspecting, previewing, scheduling, publishing, or verifying a Bilibili
  video asset pack (`.mp4`, covers, `*-B站发布文案.md`).
---

# Bilibili Auto Publisher

Pure Python 3.10+ stdlib workflow for Bilibili Creator Studio publishing. All credentials stay in `~/.bilibili/cookies.json`, and default column settings merge built-in `profiles/vibe-coding-ganhuo.json` with user overrides under `~/.bilibili/profiles/`.

## Hard Safety Rules

1. **Read-Only by Default**: `inspect`, `preview`, and `verify` NEVER perform write/upload actions.
2. **Explicit Confirmation Required for Publishing**: NEVER auto-submit a video upload (`publish`) without either:
   - Explicit user click/confirmation inside the local Web Studio (`preview`), OR
   - Explicit user instruction to run CLI `bin/bili-publish publish ... --now` / `--at "<time>" --yes`.
3. **Adorder + Schedule Lock Guardrail**: When both **视频带货 (`adorder_id`)** and **定时发布 (`dtime`)** are enabled, Bilibili locks scheduled edits after submission. Always require explicit double confirmation before publishing.
4. **Duplicate Receipt Protection**: If `.bili_publish_receipt.json` already exists in the asset pack, stop and alert the user rather than re-uploading unless they explicitly request `--force`.

---

## 4-Step Agent Workflow

### Step 1: Inspect the Asset Pack

Run the CLI inspector to scan `.mp4`, `16:9` / `4:3` covers, `*-B站发布文案.md`, merged profile (`Vibe Coding干货`), and any existing `.bili_publish_draft.json` / `.bili_publish_receipt.json`:

```bash
<plugin_root>/bin/bili-publish inspect "<pack_dir>" --json
```

Check the JSON output for:
- Video file path & size, `16:9` and `4:3` cover paths & dimensions.
- Parsed raw titles (usually 3), 10 backtick tags, description (footer stripped), and first-paragraph dynamic text.
- Existing `.bili_publish_receipt.json` (if present, warn the user that this pack was already published and offer `verify` instead).

### Step 2: Semantic Title Fusion (Agent-First)

**Strictly perform semantic title fusion before launching the preview studio.** Do not rely on mechanical truncation or pipe concatenation.

Follow the fusion formula:
- **Front `18~22` chars (First-Screen Hook)**: Core entity + pain-point / contrast hook so mobile feeds show the full hook before truncation.
- **Back `15~30` chars (Search Tail)**: 1~2 natural-sentence high-frequency search phrases that complete the thought smoothly.
- **Total Length**: Strictly **`35~55` chars** (hard Bilibili cap `≤80` chars).
- **Forbidden**: Multi-pipe (`｜` / `|`) mechanical stitching, repeated keyword stuffing, or truncated half-phrases.

Generate **1 主推 (`--title-main`) + 2 备选 (`--title-alt`)** and verify each candidate's character count falls within `35~55` chars. See [references/api-and-title-spec.md](references/api-and-title-spec.md) for detailed examples and scoring rules.

### Step 3: Launch Local Visual Preview Studio

Start the detached local Web Studio with your 3 fused title candidates:

```bash
<plugin_root>/bin/bili-publish preview "<pack_dir>" \
  --daemon --open --json \
  --title-main "<主推标题>" \
  --title-alt "<备选标题1>" \
  --title-alt "<备选标题2>"
```

What `preview` does (strictly read-only):
- Fetches live partition activities (`topic/type`) and keyword topics (`topic/search`), prioritizing `mission_id > 0` official reward activities while penalizing entertainment noise.
- Fetches account seasons (defaulting to `Vibe Coding干货` season `9847713 / 11064112`) and interactive guide-card `auto_create` status.
- Opens the local browser studio where the user can:
  - Review the `.mp4` video and `16:9` / `4:3` dual covers with a toggleable **bottom-right `22% × 28%` duration badge safe-zone overlay**.
  - Switch between the 3 fused titles and 3 raw `.md` titles, with a live `18~22` hook marker and `35~55` length meter.
  - Edit `1+9` tags (1 bound activity topic + 9 deduplicated custom tags), toggle AI creation statement (`creation_statement: {"id": 1}` 「含AI生成内容」), audio flags (Dolby + Hi-Res), season, and video commerce (`adorder_id`).
  - Set immediate or scheduled release (`≥5m` to `≤15d`, routed via `biliup upload --submit web --dtime <ts>`).
  - Click **发布** to trigger the 4-step SSE streaming pipeline (`upload_cover_43` → `submit_archive` → `add_season` → `verify_readback`).

Report the preview URL, preflight summary (matched activity topic, season, cover status, and the 3 fused titles) to the user and wait for them to review/publish in the browser.

### Step 4: Collect Receipt & Present Readback Verification

Once publishing finishes (or when checking an existing submission), inspect `.bili_publish_receipt.json` and/or run readback verification:

```bash
<plugin_root>/bin/bili-publish verify "<bvid_or_pack_dir>" --json
```

Present a concise readback checklist covering:
- **BV / AID** and studio link
- **Final Title** (char count) & **Dual Covers** (`16:9` + `4:3` BFS URL)
- **Partition & Flags**: `tid: 231` / `human_type2: 1011`, creation statement (`creation_statement: {"id": 1}` 「含AI生成内容」), self-made no-reprint (`copyright: 1`, `no_reprint: 1`), Dolby / Hi-Res
- **1+9 Tags & Activity**: bound `topic_id` + `mission_id` + 9 custom tags
- **Season & Commerce**: `episodes/add` season binding & `adorder_id` state
- **Schedule & Guide Card**: `dtime` (if scheduled) and `player/wbi/v2` `guide_attention` / `auto_create` readback status

---

## Deep Reference

For the complete title fusion formula, good vs. bad examples, Bilibili Creator Center `x/vu/web/add/v3` `extra_fields` contract, `biliup 1.5.1` `--dtime` trap details, and error code troubleshooting, read [references/api-and-title-spec.md](references/api-and-title-spec.md).
