---
name: commodity-news-daily
description: 国际大宗商品与衍生品市场每日公开新闻采集、三段式日报排序与基于存证 PDF 的中文初稿归档。当用户发出每日采编或历史日期补采指令时使用。
---

# 每日新闻采编与日报归档

本技能是该项目唯一采编入口。**只读与可逆操作（检索、抓取、合并、排序）可自动执行；删除、覆盖等不可逆动作必须输出清单并经用户显式确认后方可执行。**

## 前置（每次执行前）

1. 先完整阅读项目根目录下的 `./WORKBUDDY_INSTRUCTIONS.md`。
2. **依赖完整性校验（必做）**：执行 `python3 ./verify_skill_deps.py`，核对 `./skill_manifest.json` 中各脚本版本与 SHA-256 校验和，校验失败即中止执行。
3. **网络体检（必做，约 10 秒）**：执行 `python3 ./preflight_net_check.py`。
   - 退出码 0 → 继续；
   - 退出码 1（致命故障）→ 停止采集，把失败清单与处置建议告知用户。
4. **环境自检**：`python3 -c "import playwright, bs4, feedparser, pypdf"` 验证核心依赖。

## 采集合规边界

- 仅采集公开可访问页面（官方交易所、监管机构及公开资讯源）；
- 不伪造 UA/浏览器指纹、不切换 IP、不破解验证码、不规避 HTTP 403 与付费墙；
- 付费授权或强反爬商业站点不纳入自动化采集链路，由人工定向查阅或官方授权渠道获取。

## 执行链条

| 用户说 | 执行 |
|---|---|
| 爬取今天的一类新闻并生成日报 | `python3 ./run_daily_pipeline.py --category 一` |
| 爬取今天的二类新闻并生成日报 | `python3 ./run_daily_pipeline.py --category 二` |
| 爬取今天的三类新闻并生成日报 | `python3 ./run_daily_pipeline.py --category 三` |
| 爬取 YYYY-MM-DD 的一类新闻 | `python3 ./run_daily_pipeline.py --category 一 --date YYYY-MM-DD` |

完整流程：
1. **Wave 1–2 采集**：运行上述流水线命令（策略 A 官方公开源 / 策略 B FOW 与 Mondo Visione 公开检索）。
2. **Wave 3 合并**：`./manifest_merger.py` 执行 manifest 合并、跨源去重、全局 `[1]~[N]` 编号。
3. **Wave 4 排序、初稿与门禁**：`./translate_manifest_to_report.py` 按三大板块归类排序，以对应编号存证 PDF 原文事实为基础生成标注低置信度的中文初稿，并自动调用 `./report_quality_checker.py` 执行 **fail-closed 质量与原文一致性门禁**，未通过即中止交付。
4. **人工终审四查**：业务人员对照编号存证 PDF 复核主题相关性、时效、重复及专名/数字一致性，并逐条修正确认译文用词。
5. **收尾隔离（不可逆操作须确认）**：被剔除的本技能 manifest 白名单内条目移入目标目录下的 `_quarantine/` 隔离目录并生成 `pending_delete_list.json` 与 `security_audit.jsonl`，**经用户显式确认后再清理**，严禁静默物理删除或触碰非本技能产物；重编号仅针对保留的白名单条目。

## 交付

- 日报落盘：`{config.json 的 obsidian_news_dir}/{YYYY-MM-DD} 新闻（类别后缀）/`（未配置时自动回退本地工作区并提示）。
- 向用户汇报：终稿篇数与板块分布、隔离待删清单、门禁结果、存证目录位置。
