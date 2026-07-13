# API 合约：Codex 规划交接与每日任务刷新

**版本**：v1
**认证**：三个接口都要求现有 `Authorization: Bearer <token>`；任何响应不得返回 token。

## 通用计划载荷

```json
{
  "source": "codex",
  "planDate": "2026-07-13",
  "revision": "2026-07-13-v1",
  "baseRevision": null,
  "capacityMinutes": 120,
  "items": [
    {
      "sourceKey": "route-map",
      "title": "建立统一路线图",
      "note": "输出自考、考研与职业转型的统一路线",
      "urgency": 2,
      "plannedStart": "19:00",
      "plannedMinutes": 30,
      "dueAt": null
    }
  ]
}
```

### 校验

- `source`：必填，清洗后 1–32 字符。
- `planDate`：必填，严格 `YYYY-MM-DD`。
- `revision`：必填，1–64 字符。
- `baseRevision`：必填。首次计划必须为空；后续新修订必须等于服务端当前修订；同修订同内容的原请求重试可以保留原基线，并在基线校验前按幂等成功处理。
- `capacityMinutes`：30–720，缺省为 120。
- `items`：1–20 项。
- `sourceKey`：每项必填，1–80 字符，同一载荷内唯一。
- `title`：必填，最多 160 字符。
- `note`：最多 1000 字符，缺省空字符串。
- `urgency`：0–3，缺省 1。
- `plannedStart`：空或严格 `HH:MM`。
- `plannedMinutes`：5–480。
- `dueAt`：空或带时区的 ISO 时间；它表示真实截止时间，不由 `plannedStart` 推导。

校验失败统一返回 `400`，响应示例：

```json
{"ok": false, "error": "items[0].sourceKey required", "code": "INVALID_PLAN"}
```

## `POST /api/planning/codex/preview`

无副作用地规范化载荷、计算容量、差异与顺延候选。

### 成功响应 `200`

```json
{
  "ok": true,
  "plan": {
    "source": "codex",
    "planDate": "2026-07-13",
    "revision": "2026-07-13-v1",
    "contentHash": "sha256-hex",
    "capacityMinutes": 120,
    "plannedMinutes": 110,
    "remainingMinutes": 10,
    "overCapacity": false
  },
  "canApply": true,
  "alreadyApplied": false,
  "actions": [
    {
      "sourceKey": "route-map",
      "action": "create",
      "title": "建立统一路线图",
      "protectedFields": []
    }
  ],
  "carryoverCandidates": [],
  "counts": {
    "create": 1,
    "update": 0,
    "keep": 0,
    "carryover": 0,
    "remove": 0,
    "protected": 0,
    "conflict": 0
  }
}
```

### 不可应用但可展示的响应 `200`

容量超限或关联 todo 状态冲突时仍返回完整预览，但 `canApply=false`。超容量不返回部分写入。

同一修订号、不同内容返回 `409`：

```json
{
  "ok": false,
  "error": "revision already applied with different content",
  "code": "REVISION_CONFLICT"
}
```

新修订使用过期基线返回 `409`：

```json
{
  "ok": false,
  "error": "plan changed since base revision",
  "code": "STALE_PLAN",
  "currentRevision": "2026-07-13-v2"
}
```

## `POST /api/planning/codex/apply`

接收与 preview 相同载荷。服务端必须在事务内重新计算预览；只有 `canApply=true` 时才应用。

### 首次应用成功 `200`

```json
{
  "ok": true,
  "applied": true,
  "idempotent": false,
  "plan": {
    "source": "codex",
    "planDate": "2026-07-13",
    "revision": "2026-07-13-v1",
    "capacityMinutes": 120,
    "plannedMinutes": 110
  },
  "counts": {
    "created": 3,
    "updated": 0,
    "kept": 0,
    "carriedOver": 0,
    "removed": 0,
    "protected": 0
  },
  "items": []
}
```

### 幂等重复应用 `200`

```json
{
  "ok": true,
  "applied": true,
  "idempotent": true,
  "counts": {
    "created": 0,
    "updated": 0,
    "kept": 3,
    "carriedOver": 0,
    "removed": 0,
    "protected": 0
  }
}
```

### 不能应用

- `400 INVALID_PLAN`：字段无效。
- `409 REVISION_CONFLICT`：同修订异内容。
- `409 STALE_PLAN`：新修订的 `baseRevision` 不是服务端当前修订，包含 `currentRevision` 供客户端重新预览。
- `409 PLAN_NOT_APPLICABLE`：超容量或存在阻塞冲突；响应包含最新预览摘要，便于客户端重新展示。
- `401 unauthorized`：未登录或 token 无效。

任何失败都必须回滚整次写入。

## `GET /api/planning/codex?date=YYYY-MM-DD&source=codex`

读取当前账号、来源和日期的当前计划，并返回可复制给下一次 Codex 对话的上下文。

### 有计划 `200`

```json
{
  "ok": true,
  "plan": {
    "source": "codex",
    "planDate": "2026-07-13",
    "revision": "2026-07-13-v1",
    "capacityMinutes": 120,
    "plannedMinutes": 110,
    "items": [
      {
        "sourceKey": "route-map",
        "title": "建立统一路线图",
        "plannedStart": "19:00",
        "plannedMinutes": 30,
        "state": "active",
        "todo": {
          "id": 123,
          "title": "建立统一路线图",
          "done": false,
          "archivedAt": null,
          "deletedAt": null
        }
      }
    ]
  },
  "carryoverCandidates": [],
  "contextText": "计划日期：2026-07-13\n修订：2026-07-13-v1\n容量：110/120 分钟\n..."
}
```

`contextText` 只由已清洗计划字段和 todo 状态组成，不包含 token、密码、重置令牌或服务端密钥。

### 无计划 `200`

```json
{
  "ok": true,
  "plan": null,
  "carryoverCandidates": [],
  "contextText": "2026-07-13 尚未确认 Codex 日计划。"
}
```

## 账号隔离

- 任何计划、计划项、关联 todo 与顺延候选查询都必须从当前 token 的 `user.id` 开始过滤。
- 即使请求提交了其它账号的 todo ID，也不得读取或关联；本合约不接受调用方直接指定 `todoId`。
- 同一 `sourceKey` 可以在不同账号中独立存在。

## 安全渲染合约

- `title`、`note`、`plannedStart`、`revision`、`contextText` 与 AI 今日计划文本均视为不可信文本。
- Web 端必须使用 `textContent` 或等价安全节点 API；禁止把这些值拼入 `innerHTML`。
