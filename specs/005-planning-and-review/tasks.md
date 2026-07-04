# 任务：自然语言录入、计划与复盘

> 文档语言：除代码标识符、命令、环境变量、API 路径、错误码和第三方专有名词外，本任务清单使用中文。

**分支**：`005-planning-and-review` | **规格**：[spec.md](./spec.md) | **计划**：[plan.md](./plan.md)

## Phase 1：测试先行

- [x] T001 新增 `tests/test_planning_review.py`，覆盖 `/api/todos/natural` 创建任务。
- [x] T002 新增计划概览测试，覆盖今日、本周、过期分组。
- [x] T003 新增批量延期测试，覆盖过期任务延期后离开过期分组。
- [x] T004 新增复盘摘要测试，覆盖完成、活跃、过期、高优先级统计和建议。
- [x] T005 运行新增测试，确认按预期失败。

## Phase 2：后端实现

- [x] T006 在 `server.py` 新增本地自然语言解析 helper。
- [x] T007 新增 `/api/todos/natural`。
- [x] T008 新增计划概览 helper 与 `/api/planning/overview`。
- [x] T009 新增 `/api/todos/bulk-postpone`。
- [x] T010 新增复盘 helper 与 `/api/review/summary`。
- [x] T011 运行新增测试，确认通过。

## Phase 3：前端入口

- [x] T012 在 `web/index.html` 新增自然语言快速添加输入、计划面板、复盘面板。
- [x] T013 在 `web/app.js` 接入新增 API 并渲染结果。
- [x] T014 在 `web/styles.css` 补齐样式和移动端兼容。

## Phase 4：验证与收尾

- [x] T015 运行全量测试和语法检查。
- [x] T016 启动本地服务，用浏览器验证自然语言添加、计划、延期、复盘闭环。
- [x] T017 更新任务勾选状态和最终汇报。
