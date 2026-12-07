# Weekly Intelligence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 纳入每日巡检的待核、相邻与新增公告，修正每周发现和更新逻辑并发布。
**Architecture:** 现有归档加稳定情报观察层；源快照本地保存，公开事实与正文经过独立核验。普通web_export与快速情报更新共用同一模块。
**Tech Stack:** Python、unittest、静态HTML/JavaScript、GitHub Pages。
**Spec:** docs/superpowers/specs/2026-12-02-weekly-intelligence-design.md

## Global Constraints
- V1.7 A—F逻辑、字段和SHA不变；年度与周增量不互相挤占。
- 待核和相邻均展示，但不将其金额计为已核实心理市场金额。
- 不发布源Page、凭据、本地路径或原始响应；不修改二哈任务。

## Review Focus
- 日期未知、旧项目新发现、首次发现稳定及重复导入不重复计新增。
- 相邻行为干预纳入、普通文化口号及供应商名称不重新误纳。
- 当前公告与同名旧年/旧阶段不可误并。
- 动态壳、会员摘要及同页多阶段不得冒充单一已核公告。
- 公开索引/原文与历史截止均保留真实链接及状态。

### Task 1: 情报模型、日报导入与时间范围
Files: radar/intelligence.py, radar/diary_intake.py, scripts/import_daily_intelligence.py, tests/test_intelligence.py
- [x] 用待核转载、相邻课程、空日期、重复导入及截止后公告写失败测试并运行。
- [x] 实现稳定ID/首次发现、来源与核验状态；全量事项导入，明确区分目录链接。
- [x] 运行单元测试及来源事实边界校验。

### Task 2: 发现优先级与导出更新
Files: radar/weekly_discovery.py, radar/keyword_scan.py, radar/web_export.py, scripts/refresh_intelligence.py, config/source_catalog.json, config/owner_catalog.json
- [x] 为增量优先/年度独立游标、空日期可见及金额隔离写失败测试。
- [x] 实现周增量原式优先、地区跨域补查计划、来源补录；统一导出与快速更新集成。
- [x] 复用已存公开正文补库，聚合多阶段保守标记，保留上轮数据快照。

### Task 3: 页面、报告、SOP与调度
Files: publish/app.js, publish/index.html, scripts/recovery_report.py, docs/每周采集SOP.md, README.md
- [x] 展示并筛选情报类型，按公告/首次发现/重要更新归集，截止不作为排除条件。
- [x] 运行回归与浏览器组合筛选、原文及正文加载、手机布局。
- [x] 通过automation_update原地更新既有每周任务，保留时间与状态。
- [x] 同步公开源码及快照，提交发布，核对Pages和线上版本。
