---
description: "Codex 规划交接与每日任务刷新实施任务"
---

# 任务清单：Codex 规划交接与每日任务刷新

> 文档语言：除代码标识符、命令、环境变量、API 路径、错误码和第三方专有名词外，本任务清单使用中文撰写并归档。

**输入**：来自 `specs/006-codex-plan-handoff/` 的 spec、plan、research、data-model、contracts 与 quickstart
**前置条件**：需求质量清单全部通过；宪法前后检查均为 PASS；实现必须按 TDD 顺序执行。

## 格式：`[ID] [P?] [Story] 描述`

- **[P]**：不同文件、没有未完成依赖时可并行。
- **[Story]**：映射到 `spec.md` 的 US1–US4。
- 每项均包含准确文件路径；完成后改为 `[x]`。

## Phase 1：准备工作与基线保护

**目的**：保护用户已有工作区，并锁定实现前基线。

- [x] T001 核对 `D:/Codex/工作助手/.gitignore` 与 `git status`，确认未跟踪 `reports/` 不进入本轮暂存范围
- [x] T002 在 `specs/006-codex-plan-handoff/tasks.md` 记录 `python -m pytest -q` 与 `python -m py_compile server.py pg_compat.py feishu_client.py` 的实现前基线

---

## Phase 2：共享数据与事务基础

**目的**：建立所有用户故事依赖的新表和跨 SQLite/Postgres 原子写入能力。

**关键要求**：先写失败测试；本阶段完成前不得实现业务接口。

- [x] T003 [P] 在 `tests/test_pg_compat.py` 为 `_Result.rowcount` 与可重入事务上下文添加失败测试
- [x] T004 [P] 在 `tests/test_codex_plan_handoff.py` 为 `daily_plans`、`daily_plan_items`、唯一约束和既有数据保护添加失败测试
- [x] T005 运行 `tests/test_pg_compat.py` 与 `tests/test_codex_plan_handoff.py`，在 `specs/006-codex-plan-handoff/tasks.md` 记录预期失败及原因
- [x] T006 在 `pg_compat.py` 为查询结果补充 `rowcount`，把连接锁改为可重入锁，并实现持锁 psycopg 事务上下文
- [x] T007 在 `server.py` 的 `init_db()` 中新增两个计划表和查询索引，并加入 SQLite/Postgres 共用的原子事务 helper
- [x] T008 运行 Phase 2 相关测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录通过结果

**检查点**：新表可重复初始化，事务失败可回滚，既有表与数据不变。

---

## Phase 3：用户故事 1 - 预览 Codex 日计划（优先级：P1）MVP

**目标**：登录用户能提交结构化计划并看到无副作用的容量与逐项差异预览。

**独立测试**：预览 30、60、20 分钟三项计划，显示 110/120 分钟和 3 个新增，数据库无新增 todo/plan；无效输入、重复 key、跨账号数据均被隔离。

### 用户故事 1 的测试

- [x] T009 [US1] 在 `tests/test_codex_plan_handoff.py` 添加规范化、长度/日期/时段/分钟/重复 key 校验与内容摘要测试
- [x] T010 [US1] 在 `tests/test_codex_plan_handoff.py` 添加预览无副作用、110/120 容量、125/120 超限、逐项 action 与跨账号隔离接口测试
- [x] T011 [US1] 运行 US1 测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录实现前失败

### 用户故事 1 的实现

- [x] T012 [US1] 在 `server.py` 实现计划载荷规范化、内容摘要、当前计划读取和纯差异计算函数
- [x] T013 [US1] 在 `server.py` 实现 `POST /api/planning/codex/preview` 受认证路由、确定性错误码和容量门禁
- [x] T014 [US1] 运行 US1 测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录通过结果

**检查点**：US1 可独立交付为只读预览 API，尚不能写正式待办。

---

## Phase 4：用户故事 2 - 确认并幂等刷新正式待办（优先级：P1）

**目标**：用户确认后原子保存当前修订，并安全创建、更新或关联正式 todo；重复请求不重复创建。

**独立测试**：同一计划连续应用三次只创建一组 todo；同修订异内容返回冲突；用户手工字段、已完成/删除/归档任务受保护；注入失败后两个新表和 todos 全部回滚。

### 用户故事 2 的测试

- [x] T015 [US2] 在 `tests/test_codex_plan_handoff.py` 添加首次应用、v2 原始载荷原样重试幂等、同修订异内容冲突、新修订后重放旧 `baseRevision` 和重新读取关联关系测试
- [x] T016 [US2] 在 `tests/test_codex_plan_handoff.py` 添加逐字段手工修改保护、关闭任务冲突、移出不删 todo 与真实 `dueAt`/计划时段分离测试
- [x] T017 [US2] 在 `tests/test_codex_plan_handoff.py` 添加应用中途异常的事务回滚与并发唯一约束测试
- [x] T018 [US2] 运行 US2 测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录实现前失败

### 用户故事 2 的实现

- [x] T019 [US2] 在 `server.py` 实现事务内重新预览、日计划 upsert、计划项状态转换和 todo 创建/逐字段安全更新服务
- [x] T020 [US2] 在 `server.py` 实现 `POST /api/planning/codex/apply` 路由、幂等响应、冲突响应和确定性计数
- [x] T021 [US2] 运行 US2 与既有 sync/todo 测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录通过结果

**检查点**：US1+US2 形成“预览 → 确认 → 幂等任务物化”的最小业务闭环。

---

## Phase 5：用户故事 3 - 显式顺延与每日容量（优先级：P2）

**目标**：最近既往计划的未完成项只作为候选；显式复用 key 才顺延并占用容量，不自动堆积。

**独立测试**：前一天未完成项在次日预览中出现为候选但不占容量；次日显式包含同 key 时关联原 todo；前一 todo 已关闭时同 key 产生冲突，改用新 key 后才创建新的独立 todo。

### 用户故事 3 的测试

- [x] T022 [US3] 在 `tests/test_codex_plan_handoff.py` 添加最近既往计划顺延候选、未自动纳入和不计容量测试
- [x] T023 [US3] 在 `tests/test_codex_plan_handoff.py` 添加跨日复用活动 todo、关闭 todo 同 key 冲突并要求新 key、其它账号/更早日期不串入测试
- [x] T024 [US3] 运行 US3 测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录实现前失败

### 用户故事 3 的实现

- [x] T025 [US3] 在 `server.py` 实现最近既往计划查询、`carryoverCandidates` 与跨日同 key todo 复用规则
- [x] T026 [US3] 把顺延 action 与候选计数接入 `server.py` 的 preview/apply 响应
- [x] T027 [US3] 运行 US3 测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录通过结果

**检查点**：顺延遵守“显式确认、次日不加倍、容量硬门禁”。

---

## Phase 6：用户故事 4 - 持久展示、复制上下文与同步兼容（优先级：P2）

**目标**：刷新后恢复当前计划，网页可预览/应用/复制下一次 Codex 对话上下文，正式 todo 继续使用原同步合约。

**独立测试**：GET 恢复计划与 todo 状态，contextText 不含敏感字段；网页完成“输入 → 预览 → 应用 → 刷新 → 重复无新增 → 复制”，旧同步拉取仍可返回计划生成的 todo。

### 用户故事 4 的测试

- [x] T028 [US4] 在 `tests/test_codex_plan_handoff.py` 添加 GET 当前计划、空计划、上下文文本、todo 状态，以及计划生成 todo 的 sync pull、离线 sync push、tombstone、`updated_at` 冲突追赶和重复推送兼容测试
- [x] T029 [P] [US4] 在 `tests/test_frontend_ui_refresh.py` 添加 Codex 计划表单、预览/应用/复制控件和不可信文本禁用危险 `innerHTML` 的失败测试
- [x] T030 [US4] 运行 US4 后端与前端静态测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录实现前失败

### 用户故事 4 的实现

- [x] T031 [US4] 在 `server.py` 实现 `GET /api/planning/codex`、当前计划序列化和无敏感信息的 `contextText`
- [x] T032 [P] [US4] 在 `web/index.html` 增加日期、修订、容量、受控行输入、预览、确认、当前计划和复制上下文控件
- [x] T033 [US4] 在 `web/app.js` 增加计划 API 客户端、行格式解析、预览状态锁、确认刷新、当前计划安全 DOM 渲染和剪贴板复制
- [x] T034 [P] [US4] 在 `web/styles.css` 增加桌面与 390px 移动端计划交接布局
- [x] T035 [US4] 在 `web/app.js` 把既有 AI 今日计划的日期、时段和文本从 `innerHTML` 改为安全 DOM 节点渲染
- [x] T036 [US4] 运行 US4、AI 与前端静态测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录通过结果

**检查点**：Web/PWA 主流程可用，计划生成 todo 继续被旧客户端同步。

---

## Phase 7：生产安全门禁与文档

**目的**：关闭已知密码重置风险、补齐使用说明和规格状态，使新功能可以安全进入生产。

- [x] T037 [P] 在 `tests/test_ai_organizer.py` 添加密码重置响应不泄露账号存在、日志无验证码/token/完整 URL、请求 Host 不影响链接的失败测试
- [x] T038 运行密码重置安全测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录实现前失败
- [x] T039 在 `server.py` 使用 `TODO_PUBLIC_BASE_URL` 构造重置链接、输出无凭据日志，并统一已知/未知账号响应
- [x] T040 [P] 在 `README.md` 增加 Codex 行格式、三个计划接口、每日容量/顺延规则和 `TODO_PUBLIC_BASE_URL` 中文说明
- [x] T041 [P] 把 `specs/005-planning-and-review/spec.md` 状态更新为已完成，并确认 `AGENTS.md` 指向 `specs/006-codex-plan-handoff/plan.md`
- [x] T042 运行密码重置、认证和全量相关测试并在 `specs/006-codex-plan-handoff/tasks.md` 记录通过结果

---

## Phase 8：完整验收与交付

**目的**：完成自动化、真实浏览器、独立子 Agent、GitHub 和生产验证。

- [x] T043 运行 `python -m pytest tests/test_codex_plan_handoff.py -q` 并把结果记录到 `specs/006-codex-plan-handoff/tasks.md`
- [x] T044 运行 `python -m pytest tests/test_ai_organizer.py tests/test_frontend_ui_refresh.py tests/test_pg_compat.py -q` 并把结果记录到 `specs/006-codex-plan-handoff/tasks.md`
- [x] T045 运行 `python -m pytest -q`、`python -m py_compile server.py pg_compat.py feishu_client.py` 与 `git diff --check` 并把结果记录到 `specs/006-codex-plan-handoff/tasks.md`
- [x] T046 按 `specs/006-codex-plan-handoff/quickstart.md` 启动隔离本地服务，用真实浏览器在 2 分钟内完成桌面主流程，并完成 390px、重复应用、XSS 和复制上下文验收
- [x] T047 让独立子 Agent 审查 `server.py`、`pg_compat.py`、`web/`、`tests/` 与 `specs/006-codex-plan-handoff/`，并修复其确认的阻塞问题
- [x] T048 在 `specs/006-codex-plan-handoff/tasks.md` 勾选实际完成任务、记录验收摘要和仍有风险
- [x] T049 显式暂存本轮文件并核对 `git diff --cached`，确保 `reports/` 与其它用户文件未进入提交
- [x] T050 提交并推送 `codex/006-codex-plan-handoff`，确认 GitHub PR/CI 成功后合并到 `main`
- [x] T051 验证目标 `main` 提交的 Vercel Production 状态和生产 `/api/version`，并在热修复后用合成账号完成注册、预览、首次应用、重复幂等、回读与生成 todo 清理
- [x] T052 通过生产认证 UI 导入用户 2026-07-13 当日真实计划，验证 110/120 分钟、首次新增 3、重复新增 0/保留 3 及页面重载回读；个人计划正文未写入 Git 仓库

---

## Phase 9：生产 PostgreSQL 热修复

- [x] T053 [TDD] 为 API 未捕获异常增加安全结构化诊断红灯，验证日志不含异常消息、请求体、认证头、邮箱、密码或 token
- [x] T054 实现最小安全诊断并部署 Preview/Production；新实例在无业务改动时同时恢复注册和计划预览，据此把根因收敛为冻结/恢复后的 PostgreSQL 全局连接失效
- [x] T055 [TDD] 根据生产证据增加 PostgreSQL 兼容回归红灯，覆盖注册和首次计划预览
- [x] T056 实现最小 PostgreSQL 修复，运行相关测试、全量测试、语法检查和 `git diff --check`
- [x] T057 由独立子 Agent 复核热修复的正确性、数据安全与无回归风险
- [x] T058 提交并推送 `7754212`，通过 PR #9、GitHub CI 与 Vercel Preview 后合并为 `main@6e7e65a`，并确认 Vercel Production 与 `/api/version` 均为该提交
- [x] T059 在生产完成注册、预览、首次应用、重复幂等、回读和生成 todo 清理的合成冒烟；目标 Production 部署的关联路径未出现新增 `500`

---

## 依赖与执行顺序

### 阶段依赖

- **Phase 1**：无依赖。
- **Phase 2**：依赖 Phase 1，阻塞所有用户故事。
- **US1（Phase 3）**：依赖 Phase 2，是只读预览 MVP。
- **US2（Phase 4）**：依赖 US1 的规范化与差异模型。
- **US3（Phase 5）**：依赖 US2 的计划持久化与 todo 关联。
- **US4（Phase 6）**：依赖 US1–US3 的完整 API 结果。
- **Phase 7**：后端安全任务与 US4 前端可部分并行，但生产发布前必须完成。
- **Phase 8**：依赖所有实现与文档完成。

### 单个用户故事内部顺序

- 测试任务必须先写并实际观察失败。
- 纯函数/数据模型先于路由。
- 预览先于应用，应用先于顺延，后端合约先于 UI。
- 每个检查点先跑最小相关测试，再进入下一故事。

### 可并行机会

- T003 与 T004 可并行，分别修改不同测试文件。
- T028 与 T029 可并行，分别覆盖后端与前端结构。
- T032 与 T034 可在 API/元素契约确定后并行，分别修改 HTML 与 CSS。
- T037、T040、T041 可在不写同一文件时并行。

## 并行示例：用户故事 4

```text
任务 A：在 tests/test_codex_plan_handoff.py 添加 GET/context/sync 测试
任务 B：在 tests/test_frontend_ui_refresh.py 添加 UI 结构与安全渲染测试

API 合约稳定后：
任务 C：在 web/index.html 增加控件
任务 D：在 web/styles.css 增加响应式样式
```

## 实施策略

### MVP 优先

1. 完成 Phase 1–2。
2. 完成 US1，只交付无副作用预览。
3. 完成 US2，形成可确认、幂等、事务化的最小闭环。
4. 再增加顺延、UI、复制上下文与安全收尾。

### 数据与隐私边界

- 测试与浏览器验收只使用合成计划。
- 用户三年路线、院校表与真实学习记录通过生产认证会话导入，不写入代码或 fixture。
- 制造业订单/BOM/库存/采购与真实公司数据不属于本仓库。

## 实现前基线记录

- 2026-07-13，分支创建前 `main@14927b9`：`python -m pytest -q` → `65 passed in 31.63s`；`python -m py_compile server.py pg_compat.py feishu_client.py` → 通过。
- 工作区只有用户已有的未跟踪 `reports/`；本轮承诺使用显式文件列表暂存，禁止 `git add .`。
- 为项目测试创建被 `.gitignore` 排除的 `.venv`（Python 3.12.13），安装现有 `requirements.txt` 与 pytest；不产生跟踪文件。

## TDD 失败与通过记录

- `tests/test_pg_compat.py` 红灯：2 failed，缺少 `_Result.rowcount` 与 `PgConnection.atomic()`。
- `tests/test_codex_plan_handoff.py` 红灯：55 failed、4 passed、3 subtests passed；认证门禁已通过，其余失败集中在计划表尚未创建和认证后路由返回 404。
- `tests/test_frontend_ui_refresh.py` 红灯：2 passed, 2 failed，缺少 Codex 计划控件，且现有 AI 日计划把 `plan.date`/`item.text` 拼入 `innerHTML`。
- `tests/test_ai_organizer.py` 安全红灯：6 failed, 15 passed，命中冷却/账号响应差异、凭据日志、Host 构造链接与 `TODO_PUBLIC_BASE_URL` 未使用。
- Phase 2 绿灯：`tests/test_pg_compat.py` → 2 passed；新表重复初始化、外键、唯一约束和事务回滚均由计划交接测试覆盖。
- US1–US4 后端绿灯：`tests/test_codex_plan_handoff.py` → 23 passed、39 subtests passed；计划交接、顺延、并发、GET/context 与现有同步兼容全部通过。
- 后端与安全组合回归：`tests/test_codex_plan_handoff.py tests/test_ai_organizer.py tests/test_pg_compat.py` → 46 passed、39 subtests passed。
- 前端绿灯：`tests/test_frontend_ui_refresh.py` → 4 passed；`node --check web/app.js` 与前端 `git diff --check` 均通过。

## 最终验收记录

- `tests/test_codex_plan_handoff.py`：25 passed、39 subtests passed（20.53s）。
- `tests/test_ai_organizer.py tests/test_frontend_ui_refresh.py tests/test_pg_compat.py`：33 passed（13.32s）。
- 全量 `python -m pytest -q`：104 passed、39 subtests passed（54.03s）；`py_compile`、`node --check web/app.js`、`git diff --check` 均通过。
- 真实浏览器：桌面与 390×844 均通过。预览为 110/120 且待办数 0；首次确认新增 3；重复确认新增 0、保留 3；XSS 载荷只显示为文本，页面错误与控制台错误均为 0；390px 下 `scrollWidth=clientWidth=390`，三个关键按钮可见；复制按钮返回成功。截图只保存在系统临时目录。
- 独立子 Agent 首轮发现 Postgres 多实例、SQLite 共享事务、owner 防御和密码重置并发/会话风险；均补红灯后修复。最终复核无 P1 阻塞。
- 非阻塞遗留：已知账号同步等待 SMTP、未知账号立即返回，仍可能存在响应耗时侧信道；当前没有可用的真实 Postgres 测试实例，跨实例锁由 fake psycopg 顺序测试与代码审查覆盖，生产部署后继续观察。
- 已使用显式文件列表暂存并核对 `git diff --cached --name-status`/`--check`；用户的 `reports/` 保持未跟踪，未进入 index。
- GitHub 交付：功能 PR #7、诊断 PR #8 与连接恢复 PR #9 均已通过 CI 并合并；连接恢复提交 `7754212` 合并为 `main@6e7e65a`。
- Vercel 交付：连接恢复 Preview 与 Production 均为 `READY`，公开生产别名的 `/api/version` 和 `/api/health` 均返回 `6e7e65a`。
- 生产合成冒烟：注册、预览、首次应用、重复幂等、回读与生成 todo 清理全部成功；首次新增 1，重复新增 0/保留 1，清理后活动列表不再包含该 todo；该 Production 部署未检出相关 `500`。
- 生产真实计划：通过既有认证 UI 导入 2026-07-13 修订，预览与重载回读均为 110/120 分钟和 3 个执行项；首次新增 3，重复确认新增 0/保留 3。个人计划正文未写入仓库。
