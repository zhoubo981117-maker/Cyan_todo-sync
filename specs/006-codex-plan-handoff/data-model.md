# 数据模型：Codex 规划交接与每日任务刷新

**日期**：2026-07-13
**原则**：计划执行安排与 todo 截止语义分离；所有记录按账号隔离；新表不改动既有同步载荷。

## 实体关系

```text
users 1 ── N daily_plans 1 ── N daily_plan_items N ── 0..1 todos
```

- 一个账号在同一来源、同一日期最多有一个当前日计划。
- 一个日计划包含最多 20 个当前或已移出的计划项。
- 一个计划项可以关联一个正式 todo。
- 同一未完成 todo 可以被跨日期、相同来源与 `sourceKey` 的计划项复用，表示显式顺延。

## `daily_plans`

| 字段 | 语义 | 约束 |
|---|---|---|
| `id` | 内部标识 | 主键 |
| `owner_user_id` | 所属账号 | 必填，外键到 `users`，账号删除时级联 |
| `source` | 计划来源，例如 `codex` | 必填，1–32 字符 |
| `plan_date` | 执行计划日期 | 必填，`YYYY-MM-DD`，按 Asia/Shanghai 解释 |
| `revision` | 调用方修订号 | 必填，1–64 字符 |
| `content_hash` | 规范化载荷摘要 | 必填，SHA-256 十六进制 |
| `capacity_minutes` | 当日可用容量 | 必填，30–720 |
| `payload_json` | 已清洗的规范化输入 | 必填，不保存登录令牌或原始对话密钥 |
| `created_at` | 首次确认时间 | 必填，UTC ISO 时间 |
| `updated_at` | 最近确认时间 | 必填，UTC ISO 时间 |

**唯一约束**：`(owner_user_id, source, plan_date)`。

**不变量**：

1. 同一修订号与同一摘要重复应用是幂等成功。
2. 同一修订号与不同摘要是 `REVISION_CONFLICT`，不得写入。
3. 首次计划的 `baseRevision` 必须为空；同修订同内容先判定为幂等成功；其余新修订的 `baseRevision` 必须等于当前 `revision`，否则是 `STALE_PLAN`。
4. `payload_json` 必须可重新计算出 `content_hash`；摘要不包含仅用于并发校验的 `baseRevision`。

## `daily_plan_items`

| 字段 | 语义 | 约束 |
|---|---|---|
| `id` | 内部标识 | 主键 |
| `daily_plan_id` | 所属日计划 | 必填，外键到 `daily_plans`，计划删除时级联 |
| `source_key` | 来源内稳定标识 | 必填，1–80 字符；同一日计划唯一 |
| `todo_id` | 关联正式待办 | 可空，外键到 `todos`，硬删除时置空 |
| `title` | 本修订期望标题 | 必填，最多 160 字符 |
| `note` | 本修订期望备注 | 必填，最多 1000 字符 |
| `urgency` | 本修订期望优先级 | 必填，0–3 |
| `due_at` | 明确的真实截止时间 | 可空；与计划建议时段不同 |
| `planned_start` | 建议执行时段 | 可空，`HH:MM` |
| `planned_minutes` | 预计投入分钟 | 必填，5–480 |
| `state` | 当前计划状态 | `active` 或 `removed` |
| `created_at` | 首次出现时间 | 必填，UTC ISO 时间 |
| `updated_at` | 最近修订时间 | 必填，UTC ISO 时间 |

**唯一约束**：`(daily_plan_id, source_key)`。

**建议索引**：

- `daily_plans(owner_user_id, source, plan_date DESC)`：当前/既往计划查询。
- `daily_plan_items(daily_plan_id, state)`：当前计划展示。
- `daily_plan_items(todo_id)`：todo 状态与人工修改保护查询。

## 正式 `todos` 的复用规则

本轮不增加 todo 列。创建的 todo 继续写入：

- 随机且稳定的 `client_id`；
- 计划项期望的 `title`、`note`、`urgency`、可选 `due_at`；
- `repeat_rule='none'`；
- `done=0`、`deleted_at=NULL`、`archived_at=NULL`；
- 当前 UTC `created_at` 与 `updated_at`。

`planned_start`、`planned_minutes` 和 `plan_date` 不写入 todo。

## 计划项状态转换

```text
不存在 ──确认新增──> active
active ──新修订仍包含──> active（更新计划字段）
active ──新修订不包含──> removed（正式 todo 保留）
removed ──后续修订重新包含──> active
```

正式 todo 的 `done/deleted/archived` 不是计划项状态。差异计算必须实时读取 todo：

- 同日当前项关联 todo 已关闭：返回 `conflict`，阻止以同 key 重新打开。
- 跨日既往项关联 todo 已关闭：同一 `sourceKey` 返回冲突；新的独立执行实例必须使用新 key。
- todo 仍活动且跨日复用同 key：返回 `carryover`，新计划项关联原 todo。

## 逐字段人工修改保护

`daily_plan_items` 中的 `title/note/urgency/due_at` 代表上次计划期望值。应用新修订时：

1. 当前 todo 字段等于旧计划值：可以更新为新值。
2. 当前 todo 字段不等于旧计划值：视为用户手工修改，保留 todo 当前值，并把字段名放入 `protectedFields`。
3. 建议时段和预计分钟只属于计划项，可直接按新修订更新。
4. 任一受保护字段都必须在预览与应用结果中可见。

## 计划差异（派生对象）

不持久化，预览与应用时计算：

| action | 含义 | 可应用行为 |
|---|---|---|
| `create` | 当前/既往没有可复用活动 todo | 创建 todo 与计划项 |
| `update` | 同日计划项变化且 todo 未被手工修改 | 更新安全字段与计划项 |
| `keep` | 输入与当前项一致 | 不写或只更新时间摘要 |
| `carryover` | 既往同 key 的 todo 仍活动 | 复用 todo，创建当前日计划项 |
| `remove` | 旧当前项未出现在新修订 | 标记 removed，保留 todo |
| `protected` | todo 至少一个字段被手工修改 | 保留这些字段，更新计划元数据 |
| `conflict` | 同修订异内容、过期基线、重复 key、关闭 todo 等 | 阻止应用 |

## 顺延候选（派生对象）

从目标日期之前最近一个存在计划的日期中选择：

- 计划项 `state='active'`；
- 关联 todo 仍未完成、未删除、未归档；
- 新输入未包含同一 `sourceKey`。

它们仅返回给用户，不写入目标日计划、不计入容量。

## 事务与并发

- 应用必须在单一事务中重新计算差异、upsert `daily_plans`、upsert/移出计划项、创建/安全更新 todos。
- SQLite 使用显式 `BEGIN IMMEDIATE/COMMIT/ROLLBACK`。
- Postgres 使用 `PgConnection.atomic()` 持有连接锁并进入 psycopg transaction；适配锁改为可重入锁，避免事务内 `execute()` 死锁。
- 数据库唯一约束是最终幂等防线；冲突必须转换为确定性 `409`，不得返回部分成功。

## 数据保留与回滚

- 第一版无删除计划 API，避免误删个人规划。
- 新修订把旧项标为 `removed`，正式 todo 始终保留。
- 回滚到旧应用版本时，新表保留但不会被读取；现有 todos 仍正常工作。
- 重新部署新版本后可按账号、来源、日期恢复当前计划。
