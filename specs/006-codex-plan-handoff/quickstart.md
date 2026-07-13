# 快速验收：Codex 规划交接与每日任务刷新

> 所有示例使用合成计划，不包含真实学校、公司订单、账号密码或生产 token。

## 1. 准备隔离环境

```powershell
$env:TODO_DATA_DIR = Join-Path $env:TEMP ("codex-plan-handoff-" + [guid]::NewGuid())
$env:TODO_PUBLIC_BASE_URL = 'http://127.0.0.1:8787'
python -m pip install -r requirements.txt
```

不要复用生产 `TODO_DATA_DIR` 或生产数据库。测试结束后停止服务并删除这个临时目录。

## 2. TDD 相关测试

先在尚未实现时运行并记录预期失败：

```powershell
python -m pytest tests/test_codex_plan_handoff.py -q
python -m pytest tests/test_pg_compat.py -q
```

实现后依次验证：

```powershell
python -m pytest tests/test_codex_plan_handoff.py -q
python -m pytest tests/test_ai_organizer.py tests/test_frontend_ui_refresh.py tests/test_pg_compat.py -q
python -m py_compile server.py pg_compat.py feishu_client.py
python -m pytest -q
git diff --check
```

必须覆盖：

- 110/120 分钟预览且无副作用；
- 125/120 分钟阻止应用；
- 同计划重复应用不重复创建；
- 同修订异内容冲突，新修订后重放旧基线请求不回滚当前计划；
- 新修订的新增、更新、保留、移出；
- 逐字段手工修改保护；
- 已完成、已删除、已归档任务保护；
- 跨日顺延与未纳入候选；
- 跨账号隔离；sync pull、离线 sync push、tombstone、`updated_at` 冲突追赶与重复推送兼容；
- 事务失败全量回滚；
- AI/Codex 文本不进入危险 `innerHTML`；
- 密码重置日志无验证码/token/完整 URL，Host 不影响链接。

## 3. 启动本地服务

```powershell
python server.py
```

打开 `http://127.0.0.1:8787/`，注册一个合成测试账号。

## 4. Web 主流程

在“Codex 计划交接”文本框粘贴：

```text
route-map | 19:00 | 30 | 2 | 建立统一路线图 | 输出路线图草稿
project-spec | 19:30 | 60 | 2 | 编写项目规格 v0.1 | 只写用户、问题、输入、输出、边界和验收标准
english-start | 20:30 | 20 | 1 | 英语起点学习 | 学习并朗读 5 个基础项目句子
```

设置：

- 日期：`2026-07-13`
- 修订：`2026-07-13-v1`
- 容量：`120`

验收步骤：

1. 开始计时，点击“预览变化”，确认显示 `110/120 分钟`、余量 10 分钟、3 个新增。
2. 回到任务列表确认预览尚未创建任务。
3. 点击“确认应用”，确认创建 3 个正式待办。
4. 再次点击“确认应用”，确认创建数为 0，任务列表无重复。
5. 刷新页面，确认当前计划、修订、时段和分钟仍存在。
6. 手工修改一个任务标题，把修订改为 `2026-07-13-v2` 并修改同一行；预览必须显示受保护字段，应用后手工标题不被覆盖。
7. 点击“复制给 Codex”，粘贴到本地文本编辑器，确认含日期、修订、容量和任务状态，不含登录 token；从步骤 1 到此处应在 2 分钟内完成。

## 5. 容量与顺延

1. 把任一项分钟改到使总计为 125，使用新修订预览；必须显示超出 5 分钟，“确认应用”不可用。
2. 应用 7 月 13 日计划但不完成 `route-map`。
3. 将日期改为 7 月 14 日，新计划不包含 `route-map`；预览必须列出顺延候选但不计入容量。
4. 在 7 月 14 日计划中明确加入相同 `route-map` key；预览显示顺延，应用后仍关联原 todo，不创建重复任务。

## 6. 安全与响应式浏览器验收

使用真实浏览器分别检查桌面宽度和 390px：

- 输入标题 `<img src=x onerror=alert(1)>` 与 `<script>alert(1)</script>`；页面只显示文字，无弹窗，控制台无脚本执行错误。
- 预览、确认、重新加载、复制上下文按钮均可见且可操作。
- 计划项长标题换行，不撑破页面；移动端无需横向滚动。
- Network 中 preview 只发一个 POST 且任务数量不变；apply 成功后 GET 可恢复当前计划。

保存至少一张桌面和一张 390px 验收截图到临时目录；除非明确决定归档，不把截图混入 Git 提交。

## 7. 生产交付验证

推送功能分支并合并 `main` 后：

1. GitHub Actions 的语法检查、导入冒烟和全量 pytest 全部成功。
2. GitHub Deployment/Vercel Production 显示目标 `main` 提交部署成功。
3. 生产 `/api/version` 的 `short` 等于目标提交前 7 位。
4. 使用已登录生产会话执行一份合成的 1 项计划：预览无副作用、应用后可读、重复应用无重复；随后删除该合成 todo（计划元数据第一版保留）。
5. 用用户真实账号导入个人计划时，必须走认证 API/UI，不把长期路线或院校数据提交到公开仓库。

如果 GitHub 网络波动导致 push 失败，按项目 `AGENTS.md` 配置本机定时重试，直到远端包含目标提交并自动停用任务。
