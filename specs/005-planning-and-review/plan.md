# 实施计划：自然语言录入、计划与复盘

**分支**：`005-planning-and-review` | **日期**：2026-07-04 | **规格**：[spec.md](./spec.md)

## 摘要

本轮在现有单文件后端和原生 Web 前端上增量实现三类能力：

1. 新增 `/api/todos/natural`，用本地规则解析自然语言并创建任务。
2. 新增 `/api/planning/overview` 与 `/api/todos/bulk-postpone`，提供今日、本周、过期分组和批量延期。
3. 新增 `/api/review/summary`，基于任务数据生成最近 7 天复盘摘要。

前端沿用 `web/index.html`、`web/app.js`、`web/styles.css`，不引入构建工具和新依赖。

## 技术上下文

- 后端：`server.py`，Python 标准库 HTTP 服务，SQLite/Postgres 兼容层。
- 前端：原生 HTML/CSS/JS，无打包。
- 测试：`pytest`/`unittest`，新增接口测试先失败再实现。
- 存储：不新增表结构，复用 `todos` 的 `due_at`、`done_at`、`archived_at`、`urgency`、`reminder_minutes`。

## 宪法检查

- **个人数据归属**：PASS。所有新增 API 均按当前登录用户过滤，不跨账号读写。
- **离线友好的同步**：PASS。新增任务仍写入 `client_id`、`updated_at`，不改变 sync contract。
- **可审查的 AI**：PASS。本轮不新增 AI 供应商调用，自然语言解析使用本地规则。
- **测试门禁**：PASS。先新增失败测试，再实现。
- **简洁且可观测的实现**：PASS。不新增框架和后台任务。
- **中文归档**：PASS。规格、计划、任务和最终说明中文。

## 项目结构

```text
server.py                         # 新增解析、计划、复盘 helper 和 API 路由
web/index.html                    # 新增自然语言输入、计划/复盘面板
web/app.js                        # 新增 API 调用和渲染逻辑
web/styles.css                    # 新增轻量样式
tests/test_planning_review.py     # 新增接口测试
specs/005-planning-and-review/    # 本轮 Spec Kit 文档
```
