# 实施计划：Codex 规划交接与每日任务刷新

> 文档语言：除代码标识符、命令、环境变量、API 路径、错误码和第三方专有名词外，本计划使用中文撰写并归档。

**分支**：`codex/006-codex-plan-handoff` | **日期**：2026-07-13 | **规格**：[spec.md](./spec.md)
**输入**：来自 `specs/006-codex-plan-handoff/spec.md` 的功能规格

## 摘要

本轮在既有 Todo Sync 单体架构上增加一层独立于 todo 截止时间的“日计划”模型。登录用户可以把 Codex 的结构化日计划先提交为无副作用预览，查看容量与逐项差异，再确认应用；服务端通过来源、计划日期、修订号、`baseRevision`、稳定 `sourceKey`、内容摘要、事务和唯一约束实现幂等刷新与旧请求防回滚。确认后创建或关联现有 todos，因此完成、归档和多端同步继续复用现有链路。

同时关闭三个生产门禁：所有 Codex/AI 文本使用安全 DOM 渲染；密码重置日志不再输出验证码、令牌或完整 URL；重置链接只使用受信任的 `TODO_PUBLIC_BASE_URL`，不再信任请求 `Host`。本轮不内置新的 Codex/OpenAI Agent，不实现制造业订单风险系统，也不引入前端构建工具或新运行时依赖。

## 技术上下文

**语言/版本**：Python 3.11+；原生 HTML/CSS/JavaScript
**主要依赖**：Python 标准库；现有 `psycopg[binary]` 仅用于 Postgres；不新增应用依赖
**存储**：本地/VPS 使用 SQLite；Vercel 使用 Postgres/Neon，经 `pg_compat.py` 适配
**测试**：`pytest`/`unittest`；`python -m py_compile`；本地真实浏览器交互与响应式验收
**目标平台**：Windows 本地开发、Linux VPS、Vercel、Web/PWA；正式 todo 继续支持已有 Flutter 同步
**项目类型**：单文件 Python Web 服务 + 原生 Web/PWA + 可选 Flutter 客户端
**性能目标**：单份最多 20 项的预览与应用在本地开发环境中 1 秒内完成；查询仅扫描当前账号、目标日期及最近既往计划
**约束**：每日容量 30–720 分钟；单项 5–480 分钟；无前端构建步骤；密钥仅后端；所有用户数据按账号隔离；计划应用必须事务化
**规模/范围**：个人/小团队自托管；第一版保存每个来源、日期的一份当前修订，历史正式待办不删除

## 宪法检查

*门禁：Phase 0 research 前与 Phase 1 design 后均已复检。*

- **个人数据归属**：**PASS**。新增 `daily_plans` 与 `daily_plan_items` 仍位于项目控制的 SQLite/Postgres；不导出、不删除、不发送给新外部服务。确认应用前无写入；移出计划不删除 todo。
- **离线友好的同步**：**PASS**。计划元数据第一版为服务端/Web 能力；确认生成的 todo 继续使用现有稳定 `client_id`、`updated_at`、tombstone 和 `/api/sync/*` 合约，不修改同步载荷。
- **可审查的 AI**：**PASS**。Codex 输入必须先预览再确认；不新增供应商调用或前端密钥；日期采用 Asia/Shanghai；所有文本长度校验并安全渲染。
- **测试门禁**：**PASS**。数据库初始化、共享 API、幂等/事务、账号隔离、同步兼容、AI 文本安全和密码重置均安排自动化测试；UI 另做真实浏览器验收。
- **简洁且可观测的实现**：**PASS**。沿用单体后端与原生前端；通过两个新表、三个受认证接口和确定性结果摘要实现，不新增框架、队列或后台服务。
- **中文归档**：**PASS**。spec、plan、research、data model、contract、quickstart、tasks、README 与交付说明均使用中文。

**Phase 1 设计后复检结论**：数据模型未改变 todos/subtasks schema；API 默认无副作用；事务和唯一约束覆盖重复请求；无新增宪法违反项。

## Phase 0：研究结论

研究与取舍见 [research.md](./research.md)。核心决策如下：

1. 计划日期、建议时段、预计分钟与 todo 的真实 `dueAt` 分离，避免计划与截止语义混淆。
2. 每个账号、来源、日期只保存一个当前修订；新修订以 `baseRevision` 做乐观并发校验；`sourceKey` 只在跨日顺延活动 todo 时复用。
3. 预览和应用共用规范化与差异函数；应用在事务内重新计算，避免“预览后状态变化”的竞态。
4. Postgres 适配层补充事务上下文与 `rowcount`，同时修复现有批量接口在 Postgres 上的兼容风险。
5. 前端使用受控行格式转换为结构化请求；机器客户端直接调用同一受认证 JSON 合约。
6. 密码重置链接只使用显式公开基址配置；未配置时邮件仅包含验证码说明，日志始终不含凭据。

## Phase 1：设计与合约

- 数据实体、约束、状态和迁移策略：[data-model.md](./data-model.md)
- 受认证接口、请求/响应与错误合约：[contracts/codex-plan-handoff-api.md](./contracts/codex-plan-handoff-api.md)
- TDD、API、浏览器与生产验证路径：[quickstart.md](./quickstart.md)

### 关键实现流程

```text
结构化计划请求
  → 规范化与全量校验
  → 内容摘要 + 当前计划/既往计划/关联 todo 对比
  → 无副作用预览（容量、逐项 action、顺延候选）
  → 用户确认
  → 事务内重新预览
  → upsert 日计划与计划项
  → 创建/安全更新/复用正式 todo
  → 返回确定性计数与当前计划
```

### 数据迁移与恢复

- `init_db()` 使用 `CREATE TABLE IF NOT EXISTS` 新增 `daily_plans`、`daily_plan_items` 和唯一/查询索引；既有表不新增列，不重写现有数据。
- 新表通过账号与日计划外键级联清理；计划项删除日计划时级联，关联 todo 删除时仅置空引用。
- 本轮不提供自动删除计划的用户路径。回滚旧版本时新表会被忽略，正式 todo 继续可用；重新部署新版本后计划关联恢复。
- 生产迁移前后分别验证 `/api/version`、登录、todo 列表和计划 GET；任何初始化失败必须阻止该实例继续处理计划应用。

## 项目结构

### 本功能文档

```text
specs/006-codex-plan-handoff/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── codex-plan-handoff-api.md
├── checklists/
│   └── requirements.md
└── tasks.md
```

### 源码结构（仓库根目录）

```text
server.py                         # 新表、规范化/差异/应用服务、受认证路由、密码重置安全
pg_compat.py                      # Postgres rowcount 与事务上下文
web/index.html                    # Codex 计划交接输入、预览、当前计划与复制入口
web/app.js                        # API 接入、受控行解析、安全渲染、复制上下文
web/styles.css                    # 计划交接与移动端样式
tests/test_codex_plan_handoff.py  # 计划 API、事务、幂等、隔离、容量、保护和顺延测试
tests/test_ai_organizer.py        # AI 日计划渲染输入与密码重置安全回归辅助
tests/test_frontend_ui_refresh.py # 前端结构与危险渲染模式静态回归
tests/test_pg_compat.py           # Postgres 适配结果与事务接口单元测试
README.md                         # 使用格式、API、TODO_PUBLIC_BASE_URL 与部署说明
AGENTS.md                         # 当前 Spec Kit 计划入口
```

**结构决策**：沿用现有单文件后端和原生 Web 结构。计划规则仍放在 `server.py`，以避免为一个最多 20 项的个人计划流程新增服务层框架；通过命名清晰的纯函数与独立测试文件控制单体回归风险。

## TDD 与实施顺序

1. 先写数据初始化、规范化、预览无副作用、容量、幂等、同修订冲突、过期基线重放、手工修改保护、关闭任务保护、跨账号隔离、顺延候选和事务回滚测试，并确认失败。
2. 最小实现新表与纯预览逻辑，使预览测试通过。
3. 实现事务适配和应用逻辑，使幂等/回滚/保护测试通过。
4. 补齐计划生成 todo 的 sync pull、离线 sync push、tombstone、`updated_at` 冲突追赶与重复推送测试；再写密码重置和安全渲染回归测试并确认失败，再修后端与 DOM 渲染。
5. 接入 Web UI；先补静态结构测试，再用真实浏览器验证“预览 → 确认 → 刷新 → 重复确认无新增 → 复制上下文”。
6. 运行相关测试、全量测试、语法检查、diff 检查与生产版本验证。

## 验证命令

```powershell
python -m pytest tests/test_codex_plan_handoff.py -q
python -m pytest tests/test_ai_organizer.py tests/test_frontend_ui_refresh.py tests/test_pg_compat.py -q
python -m pytest -q
python -m py_compile server.py pg_compat.py feishu_client.py
git diff --check
```

浏览器验证使用临时 `TODO_DATA_DIR`、动态端口和合成账号；确认桌面与 390px 移动端页面可操作，控制台无错误，结束后清理临时数据与服务进程。生产合并后以目标提交的 GitHub CI、Vercel Deployment 状态和 `/api/version` 短提交号交叉验证。

## 复杂度追踪

无宪法 FAIL，不需要复杂度豁免。

## 生产 PostgreSQL 热修复迭代（2026-07-13）

- 首次合并提交 `e9ddd20` 已由 GitHub CI 与 Vercel Production 成功部署，公开生产别名的 `/api/version` 返回相同提交。
- 生产合成冒烟实际发现 `POST /api/register` 返回 `500`；复用既有认证会话后，`POST /api/planning/codex/preview` 同样返回 `500`，而计划 GET 与静态页面正常。
- 热修复先补安全诊断红灯：运行时异常日志必须只包含方法、路径、异常类型、SQLSTATE 与不带局部变量的堆栈位置，禁止记录异常消息、请求体、认证头或凭据。
- 取得生产异常位置后，再补精确 PostgreSQL 回归测试与最小修复；重新运行全量测试、子 Agent 复核、PR/CI、Production 版本核验和完整合成冒烟，最后才导入真实日计划。
- 诊断补丁 `67bc1c9` 的 Preview 使用新实例时注册成功；合并为 Production `66cdd9a` 后，同一份生产数据库上的注册和计划预览也从稳定 `500` 立即恢复，且业务逻辑没有变化。该冷启动对照把根因收敛到 Vercel 冻结/恢复后复用失效的全局 PostgreSQL 连接；正式修复采用“请求前只读 ping，失败后按原 DSN 重连，再进入业务 SQL”，不直接重试不确定提交状态的写语句。
- 正式修复 TDD 覆盖请求入口预检、首次探测失败后单次重连、重连失败传播、替换连接再次探测失败传播，以及事务内断线绝不切换到新 autocommit 连接；红灯均在实现前观察。相关套件为 `35 passed, 39 subtests passed`，全量为 `111 passed, 39 subtests passed`，`py_compile`、`node --check` 与 `git diff --check` 均通过。
- 独立子 Agent 复审先发现事务中的 `execute` 可能在连接失效时越过原事务重连，随后又指出事务内显式 `ping` 的同类边界；两项均补红灯并修复。最终复核确认无 P1/P2 阻断，嵌套及异常路径会把事务深度恢复为 0，且不会自动重试提交状态不确定的业务写入。

## 最终生产交付记录（2026-07-13）

- 连接恢复提交 `7754212` 经 PR #9 的 GitHub CI 与 Vercel Preview 验收后合并为 `main@6e7e65a`；Vercel Production 状态为 `READY`，公开生产别名的 `/api/version` 与 `/api/health` 均返回该提交。
- Production 合成闭环完成注册、预览、首次应用、重复幂等、回读和生成 todo 清理：首次新增 1，重复新增 0/保留 1，清理后该 todo 不再出现在活动列表；随后按 deployment 过滤的运行时日志未检出 `500`。
- 既有认证 UI 已完成 2026-07-13 真实日计划导入：预览为 110/120 分钟、首次新增 3，重复预览显示可安全重试，重复确认新增 0/保留 3；页面完全重载后仍回读到同一修订、容量与 3 个执行项。个人计划正文未写入规格、测试或 Git 提交。
