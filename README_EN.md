<div align="center">
  <img src="assets/logo.svg" alt="Bilibili Auto Publisher Logo" width="108" />
  <h1>Bilibili Auto Publisher</h1>
  <p>
    <strong>Zero-Dependency Pure-Stdlib Bilibili Creator Studio Automation Plugin</strong>
  </p>
  <p>
    <em>Agent-driven 35-55 char semantic title fusion, dual 16:9/4:3 cover review with duration safe-zone overlay, 1+9 activity topic binding, 5m-15d scheduling, and SSE streaming publish verification.</em>
  </p>

  <p>
    <a href="./README.md">简体中文</a> | <strong>English</strong>
  </p>

  <p>
    <a href="https://github.com/CaiJichang212/bilibili-auto-publisher/releases"><img src="https://img.shields.io/badge/Version-v1.2.0-blue?style=flat-square" alt="Version" /></a>
    <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="License" /></a>
    <a href="https://github.com/CaiJichang212/bilibili-auto-publisher/stargazers"><img src="https://img.shields.io/github/stars/CaiJichang212/bilibili-auto-publisher?style=flat-square&logo=github" alt="GitHub Stars" /></a>
    <a href="https://github.com/CaiJichang212/bilibili-auto-publisher/network/members"><img src="https://img.shields.io/github/forks/CaiJichang212/bilibili-auto-publisher?style=flat-square&logo=git" alt="GitHub Forks" /></a>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib)-00A1D6?style=flat-square" alt="Zero Dependencies" />
  </p>

  <p>
    <a href="#features">Features</a> •
    <a href="#studio">Preview Studio</a> •
    <a href="#architecture">Architecture</a> •
    <a href="#benchmarks">Comparison</a> •
    <a href="#quick-start">Quick Start</a> •
    <a href="#cli-reference">CLI & Layout</a> •
    <a href="#releases">Releases</a> •
    <a href="#license">License</a>
  </p>
</div>

---

> **One-Line Pitch**: Feed a local video asset pack (`.mp4` + dual covers + publish copy) → run Agent semantic title fusion & local visual preflight review → submit via `biliup upload --submit web` with `5m–15d` scheduling, season binding, and live readback verification.

<a id="features"></a>
## ✨ Key Features

- **Pure Python 3.10+ Stdlib (Zero Dependencies)**: Built solely on Python's standard library (`http.server`, `urllib.request`, `json`, `subprocess`, `unittest`) with no `pip install` or virtualenv required. Credentials stay strictly outside the repo at `~/.bilibili/cookies.json`.
- **35–55 Char Semantic Title Fusion & Ruler**: Pairs Agent-generated fused titles with a live `18–22` char first-screen hook marker, `35–55` optimal length zone (`≤80` hard cap), keyword-stuffing detection, and one-click switching between fused and raw `.md` titles.
- **Dual Cover Review & Duration Safe-Zone Overlay**: Inline `.mp4` playback with HTTP `Range` (`206 Partial Content`) seeking, side-by-side `16:9` and `4:3` cover inspection, local cover re-upload, and a toggleable bottom-right **`22% × 28%` duration badge safe-zone overlay**.
- **1+9 Activity Topic Matrix & Column Profiles**: Fetches live `topic/type` and `topic/search` activities, prioritizes `mission_id > 0` official reward topics, deduplicates 9 custom tags, and merges column templates (`profiles/*.json`) for partition, AI generation mark, no-reprint, Dolby/Hi-Res audio, seasons, and commerce toggles.
- **Short-Window Scheduling & Safety Guardrails**: Delegates upload and `x/vu/web/add/v3` submission to top-level `biliup upload --submit web` to bypass legacy `≥4h` scheduling limits, supporting **`5m ~ 15d`** scheduling. Includes a mandatory double-confirmation modal when **commerce + scheduled publish** are both active, auto-saved `.bili_publish_draft.json`, and duplicate-upload protection via `.bili_publish_receipt.json`.
- **4-Step SSE Streaming Publish & Live Readback**: Streams real-time progress across `upload_cover_43` → `submit_archive` → `add_season` → `verify_readback` and renders a complete post-publish verification dashboard.

---

<a id="studio"></a>
## 🎬 Visual Preview Studio

### Media Review, Dual Covers & Semantic Title Fusion
![Visual Preview Studio — Media Review, Dual Covers & Semantic Title Fusion](assets/工作台1.png)

### 1+9 Tag Matrix, Scheduling & 4-Step Streaming Publish Dashboard
![Visual Preview Studio — 1+9 Tag Matrix, Scheduling & 4-Step Streaming Publish Dashboard](assets/工作台2.png)

---

<a id="architecture"></a>
## 📐 Architecture & Workflow

```mermaid
flowchart LR
    S1["Stage 1 Preflight\ninspect asset pack"] --> S2["Stage 2 Title Fusion\n35-55 char gate"]
    S2 --> S3["Stage 3 Visual Studio\ndual covers + 1+9 topics"]
    S3 -.->|"edit draft / swap cover"| S3
    S3 --> S4["Stage 4 Streaming Publish\nbiliup upload --submit web"]
    S4 --> S5["Stage 5 Live Readback\nseason + guide card check"]
```

---

<a id="benchmarks"></a>
## ⚡ Workflow Comparison

| Dimension | Manual Creator Studio Web UI | Bilibili Auto Publisher |
| :--- | :--- | :--- |
| **Title Optimization** | Manual copy-paste; easy to miss `18–22` hook or exceed length | 3 Agent-fused candidates + live ruler & keyword-stuffing checks |
| **Dual Cover Review** | Separate uploads; key text often obscured by duration badge | Side-by-side `16:9` / `4:3` preview + toggleable `22% × 28%` overlay |
| **Activity Topics & Tags** | Manual search for activities and 10 tags; easy to miss rewards | Live activity fetch prioritizing `mission_id > 0` + 1+9 deduplication |
| **Scheduling & Safety** | Lost form state on refresh; legacy CLI blocked at `≥4h` | `5m–15d` scheduling + auto-drafts + receipt guard + double confirm |
| **Post-Publish Checks** | Manual page refresh to verify covers, season, and archive state | 4-step SSE streaming progress + automated live readback table |

---

<a id="quick-start"></a>
## 🚀 Quick Start

### 1. Prerequisites
- Python **3.10+** (pure stdlib, no third-party Python packages required)
- `biliup` CLI installed and authenticated with `~/.bilibili/cookies.json`

### 2. Clone & Mount to Workspace
Mount into a dedicated workspace without polluting global `~/.gemini` or `~/.agents`:

```bash
git clone https://github.com/CaiJichang212/bilibili-auto-publisher.git
cd bilibili-auto-publisher

# Replace <your-workspace> and <repo-dir> with your actual paths
mkdir -p "<your-workspace>/.agents/plugins" "<your-workspace>/.agents/skills"
ln -sfn "<repo-dir>" "<your-workspace>/.agents/plugins/bilibili-auto-publisher"
ln -sfn "<repo-dir>/skills/bilibili-auto-publisher" "<your-workspace>/.agents/skills/bilibili-auto-publisher"
```

### 3. Inspect Asset Pack & Launch Visual Preview Studio
```bash
# Read-only asset pack preflight
bin/bili-publish inspect "<pack_dir>" --json

# Launch local Visual Preview Studio (auto-replaces stale preview daemons)
bin/bili-publish preview "<pack_dir>" \
  --port 18765 --daemon --open --json \
  --title-main "<Primary Fused Title>" \
  --title-alt "<Alternative Title 1>" \
  --title-alt "<Alternative Title 2>"
```

### 4. Publish & Verify Readback
Submit directly from the Visual Preview Studio with SSE streaming, or publish via CLI:

```bash
# Publish via CLI (requires explicit --now or --at <time> and --yes)
bin/bili-publish publish "<pack_dir>" --at "2026-12-22 18:00" --yes

# Verify live readback status by BV ID or pack directory
bin/bili-publish verify "<bvid_or_pack_dir>" --json
```

---

<a id="cli-reference"></a>
## 🔧 CLI Reference & Directory Layout

<details>
<summary><strong>Click to expand: CLI subcommands, column profiles, and repository tree</strong></summary>

### CLI Subcommands

| Subcommand | Key Flags | Purpose |
| :--- | :--- | :--- |
| `inspect` | `<pack_dir> --json` | Read-only scan of `.mp4`, dual covers, copy `.md`, drafts, and receipts |
| `preview` | `<pack_dir> --port 18765 --daemon --open --title-main ... --title-alt ...` | Launch single-page Visual Preview Studio with stale daemon port handoff |
| `publish` | `<pack_dir> [--now \| --at "YYYY-MM-DD HH:MM"] --yes` | Run `biliup upload --submit web`, 4:3 cover upload, and season binding |
| `verify` | `<bvid_or_pack_dir> --json` | Read back live archive state, covers, season attachment, and guide card |

### Column Profiles
- Built-in profile lives at `profiles/vibe-coding-ganhuo.json` and merges user overrides from `~/.bilibili/profiles/*.json`.
- Supports partition (`tid` / `human_type2`), AI generation declaration (`neutral_mark`), no-reprint, Dolby + Hi-Res audio, season selector, and per-video commerce settings.

### Repository Tree

```text
bilibili-auto-publisher/
├── plugin.json                              # Antigravity plugin manifest & suggested prompts
├── assets/
│   ├── logo.svg                             # High-contrast transparent 256×256 SVG icon
│   ├── 工作台1.png                           # Studio screenshot: media review, dual covers & title fusion
│   └── 工作台2.png                           # Studio screenshot: 1+9 tags, scheduling & publish dashboard
├── bin/bili-publish                         # Pure-stdlib CLI entrypoint (inspect / preview / publish / verify)
├── profiles/vibe-coding-ganhuo.json         # Built-in column template (merges ~/.bilibili/profiles/*.json)
├── skills/bilibili-auto-publisher/
│   ├── SKILL.md                             # 4-step Agent workflow
│   ├── scripts/
│   │   ├── core.py                          # Asset scanning, markdown parsing, title gate & schedule checks
│   │   ├── bili_api.py                      # Bilibili API client, topic scoring, biliup runner & verify
│   │   ├── server.py                        # Local http.server + SSE streaming preview/publish backend
│   │   └── web/index.html                   # Single-page visual review & publish studio
│   └── references/api-and-title-spec.md     # Title spec, API contract & error codes reference
├── tests/test_publisher.py                  # 100% offline stdlib unittest suite
├── README.md
├── README_EN.md
├── LICENSE
└── .gitignore
```

</details>

---

<a id="releases"></a>
## 📈 Releases

| Version | Highlights |
| :--- | :--- |
| **`v1.2`** | Redesigned full-width publish dashboard with 4-step stepper & collapsible verification board; CLI auto-replaces stale preview daemons |
| **`v1.1`** | Balanced two-column Visual Studio layout and hydrated published receipt dashboard |
| **`v1.0`** | Initial release: pure-stdlib CLI, Visual Preview Studio, semantic title fusion, 1+9 activity topics & `5m–15d` scheduling |

---

## 🤝 Contributing & Support

Issues and Pull Requests are welcome. Run the 100% offline stdlib test suite before submitting:

```bash
python3 -m unittest discover -s tests -v
```

If this project saves you time on Bilibili Creator Studio uploads, consider giving it a **Star ⭐**!

[![Star History Chart](https://api.star-history.com/svg?repos=CaiJichang212/bilibili-auto-publisher&type=Date)](https://star-history.com/#CaiJichang212/bilibili-auto-publisher&Date)

---

<a id="license"></a>
## 📄 License

This project is licensed under the [MIT License](./LICENSE).
