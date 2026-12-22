# Bilibili Auto Publisher — API Contract & Title Fusion Specification (L3 Reference)

This document specifies the semantic title fusion standard, Bilibili Creator Center API field contracts, `biliup 1.5.1` CLI quirks, safety guardrails, and common error code resolutions.

---

## 1. Semantic Title Fusion Standard

### Formula

```text
[Front 18~22 chars: Core Entity + Pain-Point / Contrast Hook] + [Back 15~30 chars: 1~2 Natural-Sentence High-Frequency Search Phrases]
```

| Metric | Rule | Behavior in Studio & CLI |
| :--- | :--- | :--- |
| **First-Screen Hook Split** | `18 ~ 22` chars | Visual split ruler in Studio; must carry core entity + curiosity/pain-point hook before mobile feed truncation |
| **Target Total Length** | `35 ~ 55` chars | Optimal green zone (`optimal`) |
| **Short Zone** | `< 35` chars | Warning (`short`): under-utilizes Bilibili search indexing |
| **Long Zone** | `56 ~ 80` chars | Caution (`long`): verbose tail; acceptable if natural |
| **Hard Cap** | `> 80` chars | Blocked (`over_limit` / invalid): rejected by Bilibili API |
| **Stuffing / Pipe Guard** | Zero multi-pipe `｜` / `|` | Flags `≥2` pipes or repeated tokens as keyword stuffing |

### Good vs. Bad Examples

**Good (35~55 chars, natural sentence, clear 18~22 hook + searchable tail):**
- `Antigravity弹窗点到手软？拆透三层原生沙箱权限防线与本机远程零翻车实战口诀` (38 chars; hook `18` chars = `Antigravity弹窗点到手软？`)
- `AI编程别再无脑开Turbo权限了！Antigravity本机与远程智能体沙箱避坑实战指南` (42 chars; hook `18` chars = `AI编程别再无脑开Turbo权限了！`)
- `不装虚拟机也能防AI删库？深扒Antigravity三层终端沙箱隔离与细粒度权限配置` (40 chars; hook `13+` clear entity/contrast, zero pipes, rich search phrases)

**Bad (anti-patterns to reject):**
- `Antigravity权限｜终端沙箱｜AI编程｜防删库｜配置教程｜保姆级` — Mechanical multi-pipe stitching (`｜` ≥ 2), low CTR, triggers stuffing warning.
- `Antigravity权限管理教程` — Only 15 chars (`< 35`), wastes high-intent search tail.
- `AI编程AI工具AI智能体权限管理权限配置权限沙箱实测` — Repeated token stuffing (`AI`, `权限`).

---

## 2. Bilibili Creator Center Endpoints & `extra_fields` Contract

### Core Endpoints

| Purpose | Method & Endpoint | Key Notes |
| :--- | :--- | :--- |
| **4:3 Cover Upload** | `POST https://member.bilibili.com/x/vu/web/cover/up` | Uploads local `4:3` cover image (base64 data URI) first to obtain a `https://archive.biliimg.com/...` BFS URL |
| **Partition Activities** | `GET https://member.bilibili.com/x/vupre/web/topic/type` | Lists active official topics for partition (`type_pid` / `type_id`) |
| **Topic Search** | `GET https://member.bilibili.com/x/vupre/web/topic/search` | Searches topics by keyword; returns `topic_id` & `mission_id` |
| **Archive Submit** | `POST https://member.bilibili.com/x/vu/web/add/v3` | Invoked via `biliup upload --submit web`; accepts full payload + `extra_fields` |
| **Season List** | `GET https://member.bilibili.com/x2/creative/web/seasons` | Lists account seasons & sections (default `Vibe Coding干货`: `season_id=9847713`, `section_id=11064112`) |
| **Direct Season Bind** | `POST https://member.bilibili.com/x2/creative/web/season/section/episodes/add` | Binds newly submitted (even unpublished/scheduled) archive `aid` directly into target season/section |
| **Archive Readback** | `GET https://member.bilibili.com/x/vupre/web/archive/view` | Verifies saved title, covers, `tid`, `tag`, `dtime`, `dynamic`, `extra_fields` |
| **Guide Card Check** | `GET https://api.bilibili.com/x/player/wbi/v2` / `auto_create` | Reads `guide_attention` interactive guide card status for the archive |

### `x/vu/web/add/v3` Payload & `extra_fields` Contract

When `biliup upload --submit web` submits to `x/vu/web/add/v3`, the following fields enforce the full `Vibe Coding干货` column contract:

- **Partition**:
  - `tid`: `231` (计算机技术)
  - `human_type2`: `1011` (人工智能二级分区, inside `extra_fields`)
- **Dual Covers**:
  - Primary `16:9` cover passed via `--cover <path_16_9>`
  - Secondary `4:3` cover uploaded first and passed as `extra_fields.cover43 = "<bfs_url>"`
- **1+9 Tags & Activity Binding**:
  - Tag #1 = bound activity topic name, followed by up to 9 case-insensitively deduplicated custom tags (max 10 total).
  - `topic_id` passed in `extra_fields` (and `topic_name` if required), plus `--mission-id <id>` when `mission_id > 0`.
  - Topic ranking boosts `mission_id > 0` official reward activities and tech/AI keywords, while penalizing off-topic entertainment noise.
- **AI Declaration (`creation_statement`)**:
  - Enabled: `extra_fields.creation_statement = {"id": 1}` (`「含AI生成内容」`, paired with `copyright: 1` 自制 + `no_reprint: 1` 禁止转载).
  - Disabled: omitted completely from `extra_fields`.
- **Video Commerce (`adorder`)**:
  - Enabled: `extra_fields.adorder_id = 929388965213737000`, `extra_fields.adorder_type = 2`.
  - Disabled: omitted completely from `extra_fields`.
- **Audio & Copyright Flags**:
  - `copyright: 1` (自制), `no_reprint: 1` (未经作者授权禁止转载), `dolby: 1`, `lossless_music: 1` (Hi-Res).
  - `dynamic`: extracted from the first paragraph of the video description, strictly clamped to **`≤ 233` characters** at a natural sentence boundary (`core.clamp_dynamic_text`).

---

## 3. `biliup 1.5.1` Traps & Safety Guardrails

### Trap A: `biliup video precheck/publish` Hardcoded `≥4h` `--dtime` Limit

- **Root Cause**: In `biliup 1.5.1`, the newer subcommands `biliup video precheck` and `biliup video publish` hardcode a legacy client-side check rejecting any `--dtime` sooner than **4 hours** (`14400s`).
- **Solution**: Always invoke the **top-level** command:
  ```bash
  biliup -u ~/.bilibili/cookies.json upload --submit web --dtime <unix_ts> ...
  ```
  Top-level `biliup upload --submit web` talks directly to `x/vu/web/add/v3` without the legacy 4-hour block, natively supporting Bilibili's current **`≥ 5 minutes` (`300s`) to `≤ 15 days` (`1296000s`)** scheduling window.

### Trap B: `--json` Stdout Polluted by Rust `INFO` Logs

- **Root Cause**: Even with `--json`, `biliup` (Rust CLI) writes tracing log lines to `stdout` before the JSON object, e.g.:
  ```text
  2026-12-21 17:49:44  INFO biliup_cli::uploader: user: ...
  {"code": 0, "data": {"aid": 123456, "bvid": "BV1..."}}
  ```
- **Solution**: Strip leading non-JSON lines (or scan for the last valid JSON object `{...}` / `[...]`) before calling `json.loads()`.

### Guardrail C: Adorder + Scheduled Publish Lock

- When **both** `adorder_enabled == True` (`adorder_id` active) and `dtime` is set (scheduled publish), Bilibili locks scheduled time and commerce parameters once submitted.
- Both the Web Studio (`POST /api/publish` returns HTTP `400` unless `adorder_schedule_confirmed: true`) and CLI (`publish`) enforce explicit double confirmation before proceeding.

### Guardrail D: Duplicate Receipt Interception

- Successful publish writes `.bili_publish_receipt.json` inside the asset pack directory.
- Subsequent publish attempts detect this receipt and raise `FileExistsError` (or prompt/abort) unless explicitly overridden with `force=True` / `--force`.

---

## 4. Common Bilibili Error Codes & Troubleshooting

| Code | Meaning | Resolution |
| :--- | :--- | :--- |
| `-101` | 账号未登录 / Cookie 过期 | Re-authenticate and refresh `~/.bilibili/cookies.json` via `biliup login`. |
| `-111` | CSRF 校验失败 | Ensure `bili_jct` cookie in `~/.bilibili/cookies.json` matches the active session. |
| `-400` | 请求参数错误 | Inspect `extra_fields` JSON serialization, `tid`, `cover43`, and tag count (`≤10`). |
| `-403` | 访问权限不足 / 账号状态异常 | Verify account Creator Center permissions or season ownership. |
| `21001` | 投稿参数不合法 | Check required fields (`title ≤ 80`, `desc ≤ 2000`, `dynamic ≤ 233`, `tid`, `tag` non-empty, valid `human_type2`). |
| `21015` / `21028` | 重复投稿或标题冲突 | Change title or verify whether `.bili_publish_receipt.json` already recorded this video. |
| `21070` | 投稿频率限制 / 风控拦截 | Wait 1–5 minutes before retrying; avoid rapid repeated submissions. |
| `21540` | 定时发布时间不合法 | Ensure `dtime` is strictly within `now + 5 minutes` to `now + 15 days` and uses `biliup upload --submit web`. |
| `21588` / `21599` | 封面或活动/带货参数冲突 | Verify `4:3` cover uploaded cleanly to BFS (`cover43`) and check `topic_id`/`mission_id` or `adorder_id` eligibility. |
