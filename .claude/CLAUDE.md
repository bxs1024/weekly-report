# 全球互联网动态情报站 — 项目规范

> 自动爬取非中美地区互联网/科技动态，AI 分析后展示为情报产品。

## 沟通规范（优先级高于本文件其余技术条目）

- **用户是非程序员**。任何回复的**第一段必须是纯大白话 + 生活比喻**，把「发生了什么 / 发现了什么 / 要你决定什么」讲完整；专业词只能出现在之后，且每次出现都要紧跟一句通俗解释。
- 不许用文件名、函数名、英文缩写、数字表格代替解释；不许把「通俗版」塞在结尾；不许用「项目里技术细节多」当理由跳过。发回复前自检：用户只看前半段能不能听懂、能不能直接选 A/B/C。
- 本条与「结论先行 / 信息密度高」不冲突——结论也要用大白话写。本文件满纸技术细节，最容易堆术语，所以这条优先。

## 核心架构

- **数据采集**：`scripts/fetch_news.py` — RSS 并行采集 + HTML 降级 + 31 家公司监控
- **AI 分析管线**：方舟 V4 Flash 主链（`ARK_API_KEY`/`ARK_MODEL`，关思考必须用 `thinking:{type:"disabled"}`，`reasoning:{effort:none}` 会被静默忽略）→ DeepSeek 官方 → 豆包降级 → 程序兜底；所有事件一律先 AI 分析，失败才程序兜底（all-events-ai-first）
- **编辑层缓存**：周报/月报编辑导读存 `data/editorial_cache.json`（内容寻址：周期+输入指纹，`EDITORIAL_PROMPT_VERSION` 递增全量失效）。封档周期输入不变永不重调 AI；AI 全败沿用上一版缓存（fail-stale），无缓存才 fail-closed 终止。编辑通道 DeepSeek 官方优先，方舟留给事件分析（2026-08-28，详见 `docs/plans/2026-08-28-editorial-cache-and-ark-thinking-param.md`）
- **评分**：`signal_scoring.py` — `confidence_score`/`attention_score`/`signal_change_score`（主排序轴）；`action_type`（政策25/产品24/融资22/财报18/扩张18/招聘12）+ `domain` 正交字段；评分只排序不过滤，权重可用 `calibrate_weights.py` 离线校准
- **变化聚合**：`period_themes.py` — 月报「本月结构变化/公司变化/行业变化」三轴共用跨周门槛+前3窗口基线+覆盖率校正；区域聚合后置未做
- **P0 Agent**：`build_daily_ai_summary()` 生成「今日判断」AI 趋势分析 → `data/summary.json` → HTML 读取；`rewrite_titles_for_display()` 改写程序层泛化描述；`ai_quality_judge()` 过滤低价值 other 事件
- **Feed 生成**：`generate_feed.py` — 复用 `generate_html.build_display_context()` 的看板最终事件卡片，只推高价值且解释完整事件 → `docs/feed.xml`（Atom XML），供外部 CLI 订阅
- **页面生成**：`scripts/generate_html.py` + `scripts/template.html` → 静态 HTML
- **AIHOT 全球 AI 视野**：`aihot.yml` **只抓数据**（`data/aihot_hot.json`、`data/aihot_hot/`、`data/model_leaderboard.json`），不生成也不提交 `docs/`；页面统一由 `update.yml` 的 `render` job 生成。抓 0 条按失败处理（非零退出 + 保留旧数据不覆盖）。改这块前先读 `docs/ARCHITECTURE.md`
- **部署**：GitHub Actions + GitHub Pages（`docs/` 目录）
- **Feed 地址**：https://bxs1024.github.io/weekly-report/feed.xml

## AI 分析输出格式

每条事件输出 9 个字段：
- `event_types`：事件类型主键（funding/ma/earnings/strategy/industry_report/other）
- `content_overview`：内容概要，1-2 句客观复述事件本身发生了什么（谁、做了什么、金额/数据、进展），比 summary_short 更完整，用于卡片「内容概要」行
- `summary_short`：中英双语摘要（一句话），用作卡片标题
- `reason`：为什么重要（"所以呢"导向，对谁有影响、窗口期、连锁反应）—— 卡片展示为「点评」
- `impact`：具体受益方或受损方（卡片不展示，保留在数据中）
- `insight_label`：资金流向 / 合作机会 / 警示信号 / 趋势信号 / 中资出海
- `trend_topic`：所属趋势主题（如"中东FinTech赛道升温"）
- `canonical_company`：事件主体规范名（去修饰语、统一大小写，行业报告等无主体填空串）—— 去重指纹
- `canonical_key`：事件量化锚点（融资/财报金额统一 m 单位如"250m"，并购填被收购方，合作填对象，裁员填人数）—— 去重指纹

去重：入库层 `_is_same_event` 与展示层 `dedupe_display_events` 均先按「canonical_company + canonical_key」两项全匹配合并（AI 指纹路径；主类型不一致时用标题相似度 ≥0.42 仲裁，防 AI 判型漂移漏并），失败才回退到旧的标题相似度/锚点规则。存量事件无指纹字段自动走旧路径。跨天存量重复用 `scripts/cleanup_duplicate_events.py` 清理（默认 dry-run，--apply 生效）。详见 `docs/plans/2026-08-24-event-dedup-ai-fingerprint.md`。

卡片展示规则（template.html SSOT）：顶部只显示分层（精选/重点/观察）+ 公司名；正文 = 标题 + 内容概要（`front_overview`，优先 AI 扩写 `content_overview`，存量缺省用 `summary_short` 兜底且不与标题重复）+ 点评（`reason`）。区域（`region`）保留在数据中供日报统计与筛选，不作为卡片标签。

## 环境变量

| 变量 | 用途 | 获取地址 |
|------|------|---------|
| `DEEPSEEK_API_KEY` | 主力 AI 分析 | https://platform.deepseek.com/ |
| `DOUBAO_API_KEY` | 降级备用 AI | https://console.volcengine.com/ark/ |

## 无 CLAUDE.md 时的默认行为

进入项目后先读本文件。没有 CLAUDE.md 则按全局指令执行。

## 设计原则

- `scripts/template.html` 是设计的唯一真相来源（SSOT）
- `docs/*.html` 是自动生成物，不要直接编辑
- 三层信息架构：今日判断(30s) → 趋势分组事件(3min) → 公司导航/搜索(需要时)
- 两 tab 卡片风格统一：今日要点和全部事件使用一致的 `.daily-event` 卡片结构
- 评分徽章已移除：事件不显示分数，分数仅用于内部排序和 AI 筛选阈值
- 事件图片：左侧 100px×70px 缩略图，RSS media_content 优先 → og:image 补抓 → 无图不占位
- **事件描述降级**：`enrich()` 中 `summary_short` 在 AI 未命中时以 `reason` 兜底；`reason` 再失败则走 `_build_reason()` 程序生成
- **描述去重**：渲染层（Jinja + JS）检查 `summary_short != reason`，相同时只显示 `reason`
- **翻页初始状态**：`navigateDay()` 需在页面加载时同步 `prevDay`/`nextDay` 按钮状态，模板默认 `nav-disabled` 需 init 代码纠正

## 红线（必须先问我）

- git push、git rebase、git reset --hard
- 修改 workflow 文件（`.github/workflows/`）
- 删除 data/ 目录或 events.json
- 修改 GitHub Secrets

## 收尾与交接

- **开工先看遗漏任务清单 `.governance/BACKLOG.md`**（2026-12-08 起）：里面是「知道该做、但还没做」的事，业主明确说过「光靠我是记不住的」。**每张新任务卡必须在 front matter 写 `backlog:` 字段**，列出本单消化了哪几条、或 `backlog: []` 表示一条没碰；写进卡里的编号必须在清单里真实存在。`scripts/test_backlog_discipline.py` 强制这两条，缺字段或编号对不上直接测试失败。判断标准：清单不是排期表——有排期的活走 `docs/plans/`，这里只放「没人管就会忘」的。
- **阶段收尾固定两步**：① 代码有改动时先说「存档一下」——Agent 执行 `git commit`（本地存档，不推送），把当前代码快照存进 git；② 再跑洁癖/整理文档。①管代码快照，②管文档同步，缺一不可。
- **功能完成必须更新更新日志**：任何用户可感知的功能改动（页面、采集、分析、自动化、安全等）完成后，都要在 `data/site_updates.json` 顶部补一条版本记录（date/version/type/status/title/summary/changes），和代码一起 commit。它是产品视角的记录，不是内部开发日志，改小问题可合并为一条。断档会直接表现为「更新日志」tab 停在旧版本（2026-08-10 曾因此断档到 V3.3；2026-10-08 又因合并覆盖断档 40 天）。**该文件是人工维护资产，没有任何脚本写它**：合并线上时 `data/` 下它是唯一要取本地的那一个，其余（`events.json`/`aihot_hot.json`/`model_leaderboard.json`）都取线上。`check_data_health.py::check_updates_log_freshness()` 会反向校验「代码动了、日志记了没有」（滞后超 3 天告警，已接 CI）
- **方案阶段先落盘**：只做了方案、还没实施时，先让 Agent 把方案写成 `docs/plans/YYYY-MM-DD-主题.md`，再进入实施。只飘在对话里的方案，会话一断就丢。
- **换 Agent / 断会话时交接**：用 `D:\共享文件\AI协作工作区\02_进度同步\HANDOFF_TEMPLATE.md` 生成交接指针包——只写线索（文件路径、commit、设计文档位置）和意图/坑，状态交 git 自己查。
- **新 Agent 接手**：先读本文件 + `02_进度同步/决策记录.md`（决策已绑定 commit，可用 `git show <hash>` 溯源），再跑 `git status` + `git log --oneline -15`，然后**一句话复述对当前任务的理解，用户点头后再动手**。
- 交接记录转述对用户审阅有价值，保留；同时补关键文件指针供 Agent 精确取数。

## 环境注意事项

- **工作区位置**：`D:\共享文件\AI协作工作区\01_工作文件区\weekly-report-repo\`（2026-08 确认的唯一真实仓库；C 盘 `Documents\claude-workspace\weekly-report-repo` 和 `weekly-report-web` 都是过期的旧副本，不要用）
- **Python 路径**：`C:\Users\16120\AppData\Local\Python\bin\python`（WindowsApps 的 `python`/`python3` 是 Microsoft Store 重定向器，不可用）
- **生成 HTML 命令**：`/c/Users/16120/AppData/Local/Python/bin/python scripts/generate_html.py --force`
  （只改更新日志时改用 `--updates-only`：从 `data/site_updates.json` 单向同步日志区块，
  幂等、不碰页面其余字节；整页 `--force` 会按当天日期裁掉往期卡片）
- **跑测试**：同一个解释器（已装 jinja2/requests/bs4）：`"/c/Users/16120/AppData/Local/Python/bin/python" scripts/test_xxx.py`。全量遍历 `scripts/test_*.py`，跳过 `test_rss.py` / `test_google_news.py`（需外网）
- **git 通道首选代理（2026-11-05 实测 fetch 与 push 均一次成功）**：`github.com` 直连必失败（502 / `Empty reply from server`），`api.github.com` 与 `gh` 一直正常。统一用 `git -c http.proxy=http://127.0.0.1:7897 fetch origin main` / `git -c http.proxy=http://127.0.0.1:7897 push origin main`（Clash Verge 混合端口），别在直连上反复重试。fetch 只写 `FETCH_HEAD` 时补 `git update-ref refs/remotes/origin/main "$(git rev-parse FETCH_HEAD)"` 再 `git merge --ff-only origin/main`。
- **API 兜底仅用于没有删除文件的提交**：`.data/push_via_api.py` 走 GitHub API 建 blob → tree → commit → 更新 ref（快进追加、不改写历史；含合并提交会主动中止），只要 parent/tree/author/message 一致，建出的 SHA 与本地相同。但它**不支持删除文件**：`git_show(rev, path)` 对已删路径会崩，tree entry 也没写 `sha: null`。含删除的提交改用上面的标准 push + 代理
