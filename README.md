<div align="center">
  <img src="assets/logo.svg" alt="Bilibili Auto Publisher Logo" width="108" />
  <h1>Bilibili Auto Publisher</h1>
  <p>
    <strong>零依赖纯 Python 标准库 B 站创作中心自动化投稿插件 · 语义标题融合、双封面安全区审阅与流式发布回读</strong>
  </p>
  <p>
    <em>Zero-dependency pure-stdlib Bilibili Creator Studio automation with 35-55 char semantic title fusion, dual 16:9/4:3 cover review, 1+9 activity topic binding, and SSE streaming publish verification.</em>
  </p>

  <p>
    <strong>简体中文</strong> | <a href="./README_EN.md">English</a>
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
    <a href="#features">核心特性</a> •
    <a href="#studio">预览工作台</a> •
    <a href="#architecture">架构流程</a> •
    <a href="#benchmarks">效能对比</a> •
    <a href="#quick-start">快速开始</a> •
    <a href="#cli-reference">CLI 与目录</a> •
    <a href="#releases">版本演进</a> •
    <a href="#license">开源协议</a>
  </p>
</div>

---

> **一句话定位**：输入本地视频素材包（`.mp4` + 双封面 + 发布文案） → 经过 Agent 语义标题融合与本地可视化审阅台预检 → 通过 `biliup upload --submit web` 完成 `5m–15d` 定时/即时投稿、合集挂载与线上回读核验。

<a id="features"></a>
## ✨ 核心特性

- **纯标准库零依赖架构**：仅依赖 Python 3.10+ 标准库（`http.server`、`urllib.request`、`json`、`subprocess`、`unittest`），无需 `pip install` 或虚拟环境；鉴权 Cookie 严格隔离在仓库外的 `~/.bilibili/cookies.json`。
- **35–55 字语义标题融合与标尺**：结合 Agent 生成 3 组高点击融合标题，内置 `18–22` 字首屏钩子刻度、`35–55` 字黄金长度区间（`≤80` 硬上限）与关键词堆砌检测，支持一键切换融合标题与原稿文案标题。
- **双封面审阅与时长角标安全区**：内置支持 HTTP `Range` (`206 Partial Content`) 拖拽的 `.mp4` 播放器，并排检视 `16:9` 与 `4:3` 封面，支持本地重新上传封面与可开关的右下角 **`22% × 28%` 时长角标安全区遮罩**。
- **1+9 活动话题矩阵与专栏模板**：实时拉取 `topic/type` 与 `topic/search` 线上活动，优先匹配 `mission_id > 0` 官方激励话题，自动去重管理 9 个自定义标签，并支持 `profiles/*.json` 专栏模板（分区、AI 生成声明、自制禁转、杜比/Hi-Res、合集与视频带货开关）。
- **绕过短定时限制与全链路防呆**：底层调用顶层 `biliup upload --submit web` 提交 `x/vu/web/add/v3`，突破旧版 `biliup video` ≥4h 的定时限制，支持 **`5 分钟 ~ 15 天`** 精准定时；内置“视频带货 + 定时发布”双重确认弹窗、自动保存 `.bili_publish_draft.json` 草稿与 `.bili_publish_receipt.json` 防重投保护。
- **SSE 4 步流式投稿与回读核验**：实时推送 `upload_cover_43` → `submit_archive` → `add_season` → `verify_readback` 进度，并在投稿完成后自动回读 B 站线上状态、合集挂载与互动引导卡，生成完整回执看板。

---

<a id="studio"></a>
## 🎬 可视化预览工作台

### 视频审阅、双封面安全区与语义标题融合
![Visual Preview Studio — 媒体审阅、双封面与语义标题融合](assets/工作台1.png)

### 1+9 话题矩阵、定时调度与 4 步流式发布回读看板
![Visual Preview Studio — 1+9 话题矩阵、定时调度与流式发布看板](assets/工作台2.png)

---

<a id="architecture"></a>
## 📐 架构与工作流

```mermaid
flowchart LR
    S1["Stage 1 素材盘点\ninspect 预检"] --> S2["Stage 2 标题融合\n35-55 字语义门禁"]
    S2 --> S3["Stage 3 可视化审阅\n双封面 + 1+9 话题"]
    S3 -.->|"修改草稿 / 换封面"| S3
    S3 --> S4["Stage 4 流式投稿\nbiliup upload --submit web"]
    S4 --> S5["Stage 5 线上回读\n合集 + 引导卡核验"]
```

---

<a id="benchmarks"></a>
## ⚡ 实战效能对比

| 维度 | 传统网页创作中心手动投稿 | Bilibili Auto Publisher |
| :--- | :--- | :--- |
| **标题与文案调优** | 手动拼接，难控 `18–22` 首屏钩子与 `35–55` 黄金长度 | Agent 生成 3 组融合标题 + 实时标尺与堆砌检测，一键切换 |
| **双封面与角标防遮挡** | 需分别裁切上传，易被右下角时长角标遮挡关键文字 | 同屏对比 `16:9` / `4:3` 封面 + 可开关 `22% × 28%` 安全区遮罩 |
| **活动话题与标签配置** | 逐个搜索活动、手动填 10 个标签，易漏官方激励任务 | 实时拉取线上活动并优先排序 `mission_id > 0`，1+9 自动去重 |
| **定时投稿与防重投** | 页面刷新易丢配置，旧版 CLI 受限于 ≥4 小时定时门槛 | `5m–15d` 精准定时 + 草稿自动保存 + 回执防重投 + 双重确认 |
| **发布后核验** | 手动刷新稿件管理页逐项核对封面、合集与审核状态 | SSE 4 步流式进度 + 自动调用线上接口回读并输出核验表 |

---

<a id="quick-start"></a>
## 🚀 快速开始

### 1. 环境准备
- Python **3.10+**（纯标准库，无需安装任何第三方 Python 包）
- 已安装 `biliup` CLI 并在 `~/.bilibili/cookies.json` 完成 B 站登录态授权

### 2. 获取并挂载到工作区
推荐按工作区隔离挂载（不污染全局 `~/.gemini` 或 `~/.agents`）：

```bash
git clone https://github.com/CaiJichang212/bilibili-auto-publisher.git
cd bilibili-auto-publisher

# 挂载到指定工作区（将 <your-workspace> 与 <repo-dir> 替换为实际路径）
mkdir -p "<your-workspace>/.agents/plugins" "<your-workspace>/.agents/skills"
ln -sfn "<repo-dir>" "<your-workspace>/.agents/plugins/bilibili-auto-publisher"
ln -sfn "<repo-dir>/skills/bilibili-auto-publisher" "<your-workspace>/.agents/skills/bilibili-auto-publisher"
```

### 3. 预检素材包并启动本地可视化预览台
```bash
# 只读盘点素材包（视频、双封面、文案、草稿与回执状态）
bin/bili-publish inspect "<pack_dir>" --json

# 启动本地预览工作台（自动替换旧守护进程端口并打开浏览器）
bin/bili-publish preview "<pack_dir>" \
  --port 18765 --daemon --open --json \
  --title-main "<主推融合标题>" \
  --title-alt "<备选标题1>" \
  --title-alt "<备选标题2>"
```

### 4. 执行投稿与线上回读核验
可在预览工作台点击提交（SSE 实时流式进度），或通过 CLI 显式确认投稿并核验：

```bash
# 定时投稿（需显式指定 --now 或 --at <时间> 与 --yes）
bin/bili-publish publish "<pack_dir>" --at "2026-12-22 18:00" --yes

# 按 BV 号或素材包目录核验线上回读状态
bin/bili-publish verify "<bvid_or_pack_dir>" --json
```

---

<a id="cli-reference"></a>
## 🔧 CLI 工具链与目录结构

<details>
<summary><strong>点击展开：全部 CLI 子命令速查、专栏配置与仓库目录树</strong></summary>

### CLI 子命令速查

| 子命令 | 常用参数 | 核心作用 |
| :--- | :--- | :--- |
| `inspect` | `<pack_dir> --json` | 只读扫描素材包内的 `.mp4`、双封面、文案、草稿及历史回执 |
| `preview` | `<pack_dir> --port 18765 --daemon --open --title-main ... --title-alt ...` | 启动本地单页可视化预览工作台，自动接管并替换旧端口守护进程 |
| `publish` | `<pack_dir> [--now \| --at "YYYY-MM-DD HH:MM"] --yes` | 调用 `biliup upload --submit web` 执行投稿、4:3 封面上传与合集挂载 |
| `verify` | `<bvid_or_pack_dir> --json` | 回读线上稿件状态、封面、分集/合集挂载与互动引导卡 |

### 专栏模板与配置合并
- 内置模板位于 `profiles/vibe-coding-ganhuo.json`，运行时自动合并用户目录下的 `~/.bilibili/profiles/*.json`。
- 支持预设分区（如 `tid: 231` / `human_type2: 1011`）、AI 生成声明（`neutral_mark`）、自制禁止转载、杜比/Hi-Res 音质、合集 ID 与视频带货配置。

### 仓库目录树

```text
bilibili-auto-publisher/
├── plugin.json                              # Antigravity 插件清单与推荐 Prompt
├── assets/
│   ├── logo.svg                             # 256×256 透明高对比度 SVG 图标
│   ├── 工作台1.png                           # 工作台截图：媒体审阅、双封面与标题融合
│   └── 工作台2.png                           # 工作台截图：1+9 话题、定时与流式发布看板
├── bin/bili-publish                         # 纯标准库 CLI 入口（inspect / preview / publish / verify）
├── profiles/vibe-coding-ganhuo.json         # 内置专栏模板（自动合并 ~/.bilibili/profiles/*.json）
├── skills/bilibili-auto-publisher/
│   ├── SKILL.md                             # 4 步 Agent 标准化投稿工作流
│   ├── scripts/
│   │   ├── core.py                          # 素材扫描、Markdown 解析、标题门禁与定时校验
│   │   ├── bili_api.py                      # B 站 API 客户端、话题评分、biliup 执行与回读核验
│   │   ├── server.py                        # 本地 http.server + SSE 流式预览与发布后端
│   │   └── web/index.html                   # 单页可视化审阅与发布工作台
│   └── references/api-and-title-spec.md     # 标题规范、接口契约与错误码参考
├── tests/test_publisher.py                  # 100% 离线标准库单元测试套件
├── README.md
├── README_EN.md
├── LICENSE
└── .gitignore
```

</details>

---

<a id="releases"></a>
## 📈 版本演进

| 版本 | 核心里程碑 |
| :--- | :--- |
| **`v1.2`** | 重构全宽发布看板与 4 步进度步进器、可折叠回读核验面板，CLI 支持自动替换旧预览守护进程端口 |
| **`v1.1`** | 平衡双栏视觉工作台布局，支持已发布回执看板自动水合（Hydration）展示 |
| **`v1.0`** | 首个完整版本发布：纯标准库 CLI、可视化预览台、语义标题融合、1+9 活动话题与 `5m–15d` 定时投稿 |

---

## 🤝 参与贡献与支持

欢迎提交 Issue 或 Pull Request。提交前请先运行 100% 离线标准库单元测试确保全部通过：

```bash
python3 -m unittest discover -s tests -v
```

如果这个项目帮你省下了每次 B 站投稿的重复操作，欢迎点一颗 **Star ⭐** 支持持续迭代！

[![Star History Chart](https://api.star-history.com/svg?repos=CaiJichang212/bilibili-auto-publisher&type=Date)](https://star-history.com/#CaiJichang212/bilibili-auto-publisher&Date)

---

<a id="license"></a>
## 📄 开源协议

本项目基于 [MIT License](./LICENSE) 协议开源。
