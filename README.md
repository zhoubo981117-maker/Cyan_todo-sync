# 随记代办同步（Android + Windows）

这是一个小型自托管代办应用，适合个人或小团队在自己的服务器上使用：

- Android + Windows：直接用浏览器打开，也可以安装为 PWA。
- Android App + Windows App：仓库内包含 Flutter 客户端骨架，支持离线优先。
- 多设备同步：所有设备登录同一个服务端账号后，会看到同一份清单。
- 子任务：每个子任务都可以独立完成。
- 优先级与完成时间：每条代办都可以设置紧急程度和完成时间。

## 项目提交材料

- 小米 MiMo Orbit 提交材料：[`docs/xiaomi-mimo-orbit-submission.md`](docs/xiaomi-mimo-orbit-submission.md)

## 本地运行

推荐使用 Codex 自带的 Python 运行时：

```powershell
& 'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' .\server.py
```

启动后打开：

- Windows：`http://127.0.0.1:8787/`
- Android：`http://<your-windows-lan-ip>:8787/`，需要和 Windows 在同一个 Wi-Fi 下

## 公网部署（HTTPS）

推荐部署到 Linux VPS，并使用 Docker + Caddy 自动申请 Let's Encrypt 证书。

1. 购买域名，并把 `todo.example.com` 的 DNS A 记录指向 VPS 公网 IP。
2. 在 VPS 安全组或防火墙中开放 `80` 和 `443` 端口。
3. 在 VPS 安装 Docker 和 Docker Compose。
4. 把本项目复制到 VPS，编辑 `Caddyfile`，把 `todo.example.com` 替换成你的域名。
5. 启动服务：

```bash
docker compose up -d --build
```

然后在 Windows 和 Android 上打开 `https://todo.example.com/`。

## 服务端自动更新

在服务器上启用 systemd timer 后，服务会每分钟检查 GitHub；当 `origin/main` 更新时自动合并并重启应用：

```bash
cd /opt/Cyan_todo-sync
git pull
chmod +x deploy/update-from-github.sh
cp deploy/todo-sync-update.service /etc/systemd/system/todo-sync-update.service
cp deploy/todo-sync-update.timer /etc/systemd/system/todo-sync-update.timer
systemctl daemon-reload
systemctl enable --now todo-sync-update.timer
```

常用检查命令：

```bash
systemctl list-timers todo-sync-update.timer
journalctl -u todo-sync-update.service -n 100 --no-pager
curl http://127.0.0.1:8787/api/version
```

`/api/version` 会返回服务器当前运行的 Git 提交。网页任务栏也会显示短提交号，方便确认服务器是否已经部署到 GitHub 最新版本。

如果网页仍显示旧界面，先看顶部版本状态。浏览器记录到旧版本或 Service Worker 发现新资源时，页面会显示“发现新版本”，点击“更新页面”会清理旧缓存并刷新。若服务器更新 timer 日志出现 `Working tree is dirty`，说明服务器工作区有未提交或换行符差异，自动更新会拒绝覆盖；应先确认差异来源，再把服务器重置到可信的 `origin/main` 或清理无关本地改动后重新运行更新服务。

## Vercel / 云部署（Postgres）

在 Vercel（或其它 serverless 平台）部署时，文件系统只读、实例无状态，需要外部数据库与稳定密钥：

- **`POSTGRES_URL`**：存在即切换为 Postgres 模式（`pg_compat.py` 适配，兼容 Vercel Postgres / Neon）。在 Vercel 项目 `Storage → Create Database → Postgres` 后会自动注入，无需手填。未设置时回退本地 SQLite（`TODO_DATA_DIR`）。
- **`TODO_SIGNING_SECRET`**（**云部署强烈建议配置**）：登录令牌的签名密钥，优先级最高（高于数据库与本地文件）。设置为任意高熵随机串（例如 `python -c "import secrets;print(secrets.token_hex(32))"`）。配置后，**即使清空或更换数据库，已登录用户也不会掉登录**。不配置时：Postgres 模式会自动生成并持久化到 `app_kv` 表，本地模式持久化到 `secret.key` 文件。
- **版本号与更新提示**：版本来源优先级为 `TODO_APP_VERSION` → `VERCEL_GIT_COMMIT_SHA` → 本地 `git` → `unknown`。Vercel 默认在运行时注入 `VERCEL_GIT_COMMIT_SHA`，因此**无需任何配置**，版本徽标即可显示真实 commit，`/api/version` 与 `sw.js` 缓存名也会随每次部署变化，从而正常触发“发现新版本 → 更新页面”并自动刷新缓存。

## 密码重置邮件

忘记密码功能始终返回统一响应，不会暴露邮箱是否已注册。若要真正发送邮件，需要为 `todo-sync` 服务配置可信公开地址和 SMTP 环境变量：

```bash
TODO_PUBLIC_BASE_URL=https://todo.example.com
TODO_SMTP_HOST=smtp.example.com
TODO_SMTP_PORT=465
TODO_SMTP_USER=todo@example.com
TODO_SMTP_PASSWORD=your-smtp-password
TODO_SMTP_FROM=todo@example.com
```

`TODO_PUBLIC_BASE_URL` 是重置链接的唯一来源，必须是用户实际访问的 `http://` 或 `https://` 地址。服务不会信任请求的 `Host` 或 `X-Forwarded-Proto` 头来拼接重置链接；未配置公开地址时，邮件只包含验证码。未配置 SMTP 时不会发送邮件，也不会把验证码、token 或完整链接写入日志。

重置验证码以摘要形式保存；同一凭据连续失败 5 次后失效。重置成功会作废该账号其它重置凭据并递增会话版本，因此旧登录 token 会立即失效，需要使用新密码重新登录。

可以通过脱敏日志确认请求是否到达服务：

```bash
journalctl -u todo-sync -n 80 --no-pager
```

QQ 邮箱需要使用 SMTP 授权码，不要使用普通邮箱密码：

```bash
TODO_SMTP_HOST=smtp.qq.com
TODO_SMTP_PORT=465
TODO_SMTP_USER=your@qq.com
TODO_SMTP_PASSWORD=your-qq-mail-smtp-authorization-code
TODO_SMTP_FROM=your@qq.com
```

## Codex 计划交接

“Codex 计划交接”把对话中形成的日计划转成可预览、可确认、可重复执行的正式待办。默认每日容量为 120 分钟；预览不会写数据库，超过容量或遇到已完成、已删除、已归档任务时会阻止确认。跨日未完成项只作为顺延候选，只有下一日计划显式复用相同 `sourceKey` 才关联原待办。

网页每行使用以下格式：

```text
sourceKey | HH:MM | minutes | urgency | title | note
route-map | 19:00 | 30 | 2 | 建立统一路线图 | 输出路线图草稿
```

- `sourceKey` 在同一来源内保持稳定；已关闭工作若要作为新任务重新开始，必须使用新 key。
- `HH:MM` 可以留空，表示未指定建议时段；`minutes` 为 5–480；`urgency` 为 0–3。
- 建议时段和预计分钟只保存在日计划中，不会被当成 todo 的 `dueAt`。
- 修改表单后必须重新预览，才能点击“确认应用”；“复制给 Codex”只复制已清洗的计划和任务状态。

认证后的 API 为：

- `POST /api/planning/codex/preview`：无副作用地校验、计算容量和逐项差异。
- `POST /api/planning/codex/apply`：在事务内重新预览并幂等应用。
- `GET /api/planning/codex?date=YYYY-MM-DD&source=codex`：读取当前计划、顺延候选和下一次对话上下文。

完整载荷、冲突码和验收步骤见 [`specs/006-codex-plan-handoff/contracts/codex-plan-handoff-api.md`](specs/006-codex-plan-handoff/contracts/codex-plan-handoff-api.md) 与 [`specs/006-codex-plan-handoff/quickstart.md`](specs/006-codex-plan-handoff/quickstart.md)。

## AI 代办整理

网页端可以调用小米 MiMo，把粘贴的自然语言内容整理成可编辑的代办草稿。AI 密钥只需要配置在服务端：

```bash
TODO_AI_PROVIDER=xiaomi
TODO_AI_API_KEY=your-xiaomi-mimo-api-key
TODO_AI_MODEL=mimo-v2.5
TODO_AI_BASE_URL=https://token-plan-cn.xiaomimimo.com/v1
```

重启服务后，打开应用并使用“随记收件箱”。AI 只会先生成浏览器里的草稿，必须由你审查并点击“保存选中”后，才会写入正式代办。

随记收件箱支持按来源、AI 状态、类型、标签、是否已关联任务和关键字筛选。失败记录可以在详情中点击“重试整理”；批量清理只会软删除当前账号的随记记录，关联任务会保留。

## 公网部署（无域名，仅 IP 测试）

如果暂时没有域名，可以先用 `http://<server-ip>:8787/` 暴露服务：

```bash
docker compose -f compose.ip.yaml up -d --build
```

注意：

- 这是 **HTTP**，不是 HTTPS，只建议初期测试使用。
- 有域名后，切换到 `compose.yaml` + `Caddyfile` 使用 HTTPS。

## Flutter 客户端（离线优先）

仓库的 `flutter_app/` 目录包含 Flutter 客户端代码骨架。

开发机器需要先安装 Flutter SDK。

### 创建平台工程（一次性）

进入 `flutter_app` 目录后运行：

```bash
flutter create .
```

这会生成 Android + Windows runner 工程，同时保留现有 `lib/` 代码。

### 运行

在客户端里设置服务端 URL，例如 `https://todo.example.com`，然后注册或登录。

如果用 IP + HTTP 测试，例如 `http://1.2.3.4:8787`：

- Windows 构建通常可以直接使用。
- Android 默认可能会拦截明文 HTTP。优先使用带域名的 HTTPS；如果必须测试 HTTP，在执行 `flutter create .` 后，编辑 `android/app/src/main/AndroidManifest.xml`，在 `<application>` 标签上设置 `android:usesCleartextTraffic="true"`，或添加网络安全配置。

### 构建

- Android：`flutter build apk`
- Windows：`flutter build windows`

## 同步 API

- 拉取：`GET /api/sync/pull?since=<utc-iso>`，返回指定时间后更新的 todos/subtasks，包括删除标记。
- 推送：`POST /api/sync/push`，请求体为 `{ "todos": [...], "subtasks": [...] }`。

## 飞书收件箱

可以让飞书自建应用机器人把消息事件发送到本服务，从而自动收集随手记录。

有效的飞书文本消息会先保存为随记收件箱里的 record。如果已配置 AI，服务端会立即整理摘要、类型、标签、日期、情绪和可选代办草稿。

飞书消息**不会**直接创建正式 todo。需要打开 Web/PWA 的随记收件箱，审查 record 后，再把选中的草稿保存为正式代办。

应用服务需要配置：

```bash
TODO_FEISHU_ENABLED=1
TODO_FEISHU_VERIFY_TOKEN=your-feishu-event-verification-token
TODO_FEISHU_DEFAULT_EMAIL=you@example.com
```

在飞书开放平台启用机器人消息事件，并把事件请求地址设置为：

```text
https://todo.example.com/feishu
```

第一版不要配置 Encrypt Key。服务端会校验飞书 Verification Token，但不会解密加密事件载荷。

所有飞书创建的 record 都会保存到 `TODO_FEISHU_DEFAULT_EMAIL` 配置的 Todo 账号下。record 也会保存飞书发送者元数据和飞书消息 ID，用于避免重复投递。

机器人会在处理后回复。成功表示消息已经保存并整理成可审查草稿；失败表示原始输入已保留，但需要在 Web/PWA 中重新触发 AI 整理。

### 飞书长连接

如果飞书无法保存公网回调 URL，可以改用飞书长连接模式。该模式需要单独运行一个 worker 进程：

```bash
cd /opt/Cyan_todo-sync
python3 -m pip install -r requirements.txt
cp deploy/todo-sync-feishu.service /etc/systemd/system/todo-sync-feishu.service
```

把飞书和 AI 变量放入 `/etc/todo-sync.env`，让两个服务读取同一份配置：

```bash
TODO_FEISHU_ENABLED=1
TODO_FEISHU_APP_ID=cli_xxx
TODO_FEISHU_APP_SECRET=your-feishu-app-secret
TODO_FEISHU_DEFAULT_EMAIL=you@example.com
TODO_AI_PROVIDER=xiaomi
TODO_AI_API_KEY=your-xiaomi-mimo-api-key
TODO_AI_MODEL=mimo-v2.5
TODO_AI_BASE_URL=https://token-plan-cn.xiaomimimo.com/v1
```

然后启动 worker：

```bash
systemctl daemon-reload
systemctl enable --now todo-sync-feishu
systemctl status todo-sync-feishu --no-pager
journalctl -u todo-sync-feishu -n 100 --no-pager
```

worker 运行后，回到飞书开放平台重新检查长连接状态。新的机器人消息会保存到 `TODO_FEISHU_DEFAULT_EMAIL` 对应账号的随记收件箱，并在配置 AI 后整理为可审查草稿。

## 今日计划

网页端包含“今日计划”面板。点击“生成今日计划”后，AI 会根据当前未完成任务给出当天执行建议。第一版只展示建议，不会自动创建或修改代办。

## 归档中心

任务勾选完成后会从“活跃待办”移入当前账号的归档。点击“归档中心”可以查看已完成任务，按标题/备注、完成时间和优先级筛选，并在误操作时点击“恢复”让任务回到活跃待办。归档不是删除，另一个账号无法看到当前账号的归档任务。

## 说明

- 数据保存在 `data/app.db`（SQLite）。
- 服务端会在 `data/secret.key` 生成本地签名密钥。
- 本项目面向个人或小团队自托管场景，适合部署在可信网络中。
