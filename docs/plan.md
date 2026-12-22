### 一、目录结构与软链接安装拓扑

遵循本仓原生插件规范（零第三方 Python 依赖，纯 Python 3.10+ 标准库），在 `/Users/lzc/TNTprojectZ/AprojectZ/plugins/bilibili-auto-publisher` 下构建：

```text
bilibili-auto-publisher/
├── plugin.json                              # 插件清单 (name: bilibili-auto-publisher)
├── assets/logo.svg                          # 高对比度透明底方形 SVG 图标
├── bin/bili-publish                         # 标准库 CLI 入口 (inspect / preview / publish / verify)
├── profiles/vibe-coding-ganhuo.json         # 默认栏目模板（自动合并 ~/.bilibili/profiles/*.json，凭证留存 ~/.bilibili/cookies.json）
├── skills/bilibili-auto-publisher/
│   ├── SKILL.md                             # Agent 工作流：标题语义融合 → 拉起本地预览页 → 回收发布回执
│   ├── scripts/
│   │   ├── core.py                          # 素材包扫描、文案解析、35~55字标题门禁与离线启发式重组、≥5m~≤15d 定时校验
│   │   ├── bili_api.py                      # B站接口层：活动话题拉取打分、合集列表与直入合集、互动引导卡 auto_create 与 archive/view 回读、biliup upload 调度
│   │   ├── server.py                        # 本地 http.server + SSE 实时进度流式预览/发布服务
│   │   └── web/index.html                   # 单页可视化编辑台（视频/双封面预览、时长安全区遮罩、字数标尺、1+9标签、带货锁死二次确认、核验看板）
│   └── references/api-and-title-spec.md     # L3 参考：标题融合范式、B站字段契约与错误码排障
├── tests/test_publisher.py                  # 全量离线单元测试
├── README.md
├── LICENSE
└── .gitignore
```

**工作区软链接（仅挂载至 `Gemini创造`，不写全局）**：
- `/Users/lzc/Pictures/Gemini创造/.agents/plugins/bilibili-auto-publisher` → 插件根目录
- `/Users/lzc/Pictures/Gemini创造/.agents/skills/bilibili-auto-publisher` → `skills/bilibili-auto-publisher`

---

### 二、核心机制与关键防坑设计

1. **标题融合优化（35~55 字，硬上限 ≤80 字）**
   - **双层协同**：Agent 启动预览前按「前 18~22 字 = 核心实体 + 痛点/反差钩子；后 15~30 字 = 1~2 组自然成句高频检索词」生成 **1 主推 + 2 备选**注入预览页；CLI 内置字数分区标尺、关键词堆砌检测及离线分句重组兜底。
   - **网页交互**：实时标出 `18~22 字` 首屏钩子分界线与总字数状态灯，支持融合候选与 `.md` 原稿 3 标题一键切换及手改。
2. **双封面与媒体审阅**
   - 同屏预览 `.mp4` 视频及 `16:9` / `4:3` 双封面，内置「右下角 `22% × 28%` 时长角标安全区遮罩」预览开关与重选本地封面功能；提交时先传 `4:3` 拿 BFS URL 再随主稿一次性提交双封面。
3. **1+9 标签与全套高阶配置**
   - 实时拉取分区活动（`topic/type`）与关键词检索话题（`topic/search`），优先匹配 `mission_id > 0` 官方有奖活动并降权泛娱乐噪声；网页支持下拉切换推荐备选或实时搜词换绑（自动联动 `topic_id` + `mission_id`）+ 9 个去重自定义标签增删排序。
   - 默认载入「Vibe Coding干货」全套参数（人工智能 `human_type2: 1011` / `tid: 231`、创作声明「含AI生成内容」`id: 1` + 自制 `copyright: 1` + 禁止转载 `no_reprint: 1`、杜比 + Hi-Res、简介首段动态、合集 `9847713 / 11064112` 并支持切换账号其他合集、视频带货 `929388965213737000` 并支持单期开关）。
4. **定时校验（≥5 分钟且 ≤15 天）与 CLI 硬编码陷阱规避**
   - **底层排查发现**：`biliup 1.5.1` 的 `biliup video precheck/publish` 子命令硬编码了旧版 `≥4 小时` 本地拦截，而顶层 `biliup upload --submit web --dtime <ts>` 无此限制，故统一调度顶层 `biliup upload --submit web` 直通 `x/vu/web/add/v3`。
   - **带货锁死护栏**：「视频带货 + 定时发布」同开时，点击发布强制弹出定时锁死二次确认框。
5. **一站式流式发布、回读核验与防重回执**
   - 网页确认后通过 SSE 实时推送 4 步进度（上传 `4:3` 封面 → 视频与元数据投稿 → `episodes/add` 未公开直入合集 → 回读 `archive/view` 与互动引导卡 `auto_create` 状态）并渲染逐项核验表。
   - 素材包内自动维护 `.bili_publish_draft.json`（编辑自动存草稿）与 `.bili_publish_receipt.json`（发布回执，默认拦截重复误投），完成后同步向终端/Agent 输出结构化结果。

---

### 三、交付与实测计划

1. 完成插件全部代码、文档与离线单元测试（100% 通过）。
2. 建立 `/Users/lzc/Pictures/Gemini创造/.agents/{plugins,skills}` 双软链接并校验结构。
3. 使用测试素材包 `/Users/lzc/Pictures/Gemini创造/2026-12-20-Antigravity权限管理体系` 执行真实只读预检（实时拉取活动话题、合集列表与互动卡状态，注入 3 组融合标题），拉起本地可视化预览网页供你在浏览器中直接审阅（不自动触发写操作投稿）。