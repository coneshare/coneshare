# Nightly 生产镜像双架构（amd64 & arm64）回归测试方案

**Date:** 2026-12-01  
**Status:** Implemented (Pending Workflow Verification)  
**Dependency:** [`multi_arch_docker_images_plan.md`](./multi_arch_docker_images_plan.md)（[`coneshare#523`](https://github.com/coneshare/coneshare/issues/523)，双架构 `:rolling` 镜像上线后实施）  
**Scope:** `.github/workflows/nightly.yml`、可选 `docker-compose.prod-ci.yml`（或 workflow 内联 compose 配置）、`e2e/playwright.config.js`、`e2e/` 生产核心冒烟用例

---

## 1. 背景与现状差距

当前 `.github/workflows/nightly.yml` 通过根目录 `docker-compose.yml`（配合 `.env.template`）运行全量 Playwright E2E 与 Backend BDD 回归，属于**开发态技术栈**，与用户在 `coneshare-compose` 中运行的真实生产环境存在明显差异：

| 维度 | 当前 `nightly.yml`（开发栈） | 真实生产环境（`coneshare-compose`） |
|---|---|---|
| **镜像** | 各自的 `Dockerfile-dev` | 单体生产镜像 `conesharedev/coneshare` + `conesharedev/coneshare-mcp` |
| **前端** | Vite dev server (`npm run dev`, `:5173`) | `npm run build` 打包的 `frontend/dist` + **Nginx** 静态托管 |
| **Web / WSGI** | `python manage.py runserver` + `DEBUG=True` | **Nginx** 反向代理 + **Gunicorn** + `DEBUG=False` |
| **进程管理与权限** | 容器内直接跑单进程 | `entrypoint.py` + `gosu` 降权 + **supervisord** 托管 `nginx`/`gunicorn`/`core-serv` |
| **Go 文件服务 (`core`)** | `air` 热重载源码编译 | `backend/Dockerfile` 内复制进来的静态编译二进制 `core-serv` |
| **数据库** | **SQLite** | **PostgreSQL 14** |
| **CPU 架构** | 仅 `ubuntu-24.04` (`linux/amd64`) | `linux/amd64` + `linux/arm64`（OCI Ampere / Graviton / Hetzner ARM / Apple Silicon） |

### 开发栈覆盖不到的生产专属风险
1. **打包与多架构二进制问题**：`arm64` 镜像内 `core-serv` 二进制架构错误、`gosu` 降权或 SHA256 问题、`entrypoint.py` 启动异常、`supervisord` 子进程拉起失败。
2. **Nginx + Gunicorn 生产代理层问题**：`nginx.conf` 路由/上传大小限制问题、含中文或非 ASCII 文件名下载在 Gunicorn/WSGI 下触发 `UnicodeEncodeError`（RFC 6266 `Content-Disposition`）。
3. **Vite 生产构建分块问题**：`vite.config.js` 的 `manualChunks` 与 `React.lazy()` 在 `npm run build` 后的异步 chunk 加载异常（Vite dev server 按 ESM 即时编译，不会暴露打包产物问题）。
4. **PostgreSQL 专属行为**：SQLite 与 PostgreSQL 14 在迁移（migration）、索引、`select_for_update()` 锁及类型校验上的差异。

---

## 2. 目标与架构设计

**设计原则**：保留现有 `nightly-regression`（开发栈全量 E2E + BDD + ClamAV），不破坏既有调试便利性与覆盖度；在 `.github/workflows/nightly.yml` 中**新增并行的 `prod-image-regression` 双架构 Matrix Job**，贴近 `coneshare-compose` 的真实生产部署形态。

```text
nightly.yml (schedule 18:00 UTC / workflow_dispatch)
  ├─▶ nightly-regression [ubuntu-24.04]
  │     现有开发栈 (Dockerfile-dev + SQLite + ClamAV)
  │     全量 Playwright E2E + Backend BDD
  │
  └─▶ prod-image-regression [matrix (fail-fast: false): amd64 (ubuntu-24.04), arm64 (ubuntu-24.04-arm)]
        生产栈 docker compose (Postgres 14 + Redis 6.2 + coneshare:rolling + coneshare-mcp:rolling)
        ├─▶ 1. 拉起 Postgres 14 + Redis 6.2 并等待 healthy
        ├─▶ 2. PostgreSQL 14 迁移与测试数据初始化 (docker compose run --rm web python3 manage.py migrate + create_test_data)
        ├─▶ 3. 启动全量生产服务并做健康检查 (web / celery / video_worker / beat / mcp_server)
        ├─▶ 4. 架构与运行时断言 (docker inspect + uname -m + supervisord nginx/web/core-serv RUNNING)
        └─▶ 5. Playwright 生产核心冒烟 (BASE_URL=http://127.0.0.1 直连 Nginx :80 托管的 frontend/dist)
```

### 触发与输入参数
- **`schedule`（默认定时任务）**：默认拉取已发布的 `conesharedev/coneshare:rolling` 与 `conesharedev/coneshare-mcp:rolling`。
- **`workflow_dispatch`（手动触发）**：新增可选输入：
  - `run_prod_regression`（`boolean`, default `true`）：控制是否执行生产镜像双架构回归；
  - `prod_image_tag`（`string`, default `rolling`）：允许手工指定某个发版 tag（如 `1.12.0`）进行发版前/后双架构验证。
- **注意 `schedule` 事件下 `inputs` 为空/null 的坑**：GitHub Actions 定时触发不会自动填充 `workflow_dispatch` 的 `default` 值，且 `null != false` 会因隐式强转为 `0 != 0` 求值为 `false`，因此：
  - Job 执行条件必须写 `if: github.event_name != 'workflow_dispatch' || inputs.run_prod_regression`（不能写 `inputs.run_prod_regression != false`）；
  - 镜像 tag 必须带回退表达式：`PROD_IMAGE_TAG: ${{ inputs.prod_image_tag || 'rolling' }}`。

---

## 3. 分阶段覆盖范围

### Phase 1：生产镜像启动 + 架构校验 + 核心冒烟（优先落地）
1. **生产栈 Compose 与环境变量配置**（通过仓库内独立的 `docker-compose.prod-ci.yml` 或 CI 内联 compose 文件，直接使用预装的 `docker compose` v2，无需复制旧 Job 的 `docker-compose` 包装脚本）：
   - 服务清单对齐 `coneshare-compose/docker-compose.yaml`：
     - `postgres:14-bullseye`
     - `redis:6.2.14-alpine`
     - `conesharedev/coneshare:${PROD_IMAGE_TAG}`：`web`（映射 `127.0.0.1:80:80`）、`celery`、`video_worker`、`beat`
     - `conesharedev/coneshare-mcp:${PROD_IMAGE_TAG}`：`mcp_server`（映射 `127.0.0.1:18999:8001`）
   - **卷配置注意**：全部使用普通 Docker 命名卷（如 `postgres_data`、`redis_data`、`coneshare_data:/data`、`coneshare_media:/home/coneshare/app/media`），**不要**照搬 `coneshare-compose` 的 `external: true` 卷或宿主机 bind mount（避免 GitHub runner UID `1001` 与容器内 `coneshare` UID `1000` 的目录权限冲突）。
   - **CI 专用环境变量**：
     - 显式清空 `SENTRY_DSN=`（禁止继承 `coneshare-compose/app.env.example` 的线上 Sentry DSN，避免 Nightly 异常污染生产监控）；
     - `SITE_DOMAIN=http://127.0.0.1`（必须与 Playwright `BASE_URL` 保持完全一致，确保 `CSRF_TRUSTED_ORIGINS` 与分享链接复制域名匹配）；
     - `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`（避免空 SMTP 报错）；
     - `DEBUG=False`、`SECRET_KEY=...`、`DATABASE_URL=postgres://postgres@postgres:5432/postgres`、`REDIS_URL=redis://redis:6379`、`INTERNAL_API_TOKEN=...`、`CORE_API_URL=http://web:8080`、`STORAGE_PATH=/data`、`CONESHARE_API_URL=http://web:80/api/v1`、`MCP_TRANSPORT=streamable-http`、`MCP_PATH=/mcp/sse`、`CONESHARE_OAUTH_ENABLED=false`。
2. **启动顺序与 PostgreSQL 14 迁移初始化**：
   - 先拉起 `postgres` 与 `redis` 并等待 `healthy`；
   - 执行 `docker compose run --rm web python3 manage.py migrate` 与 `docker compose run --rm web python3 manage.py create_test_data`（`entrypoint.py` 会自动对非 `coneshare` 命令套用 `gosu coneshare` 降权执行）；
   - 迁移完成后再 `docker compose up -d` 启动 `web`、`celery`、`video_worker`、`beat`、`mcp_server`，避免 `celery`/`beat` 抢在建表前启动报错。
3. **全组件健康检查**：
   - `web`：`GET http://127.0.0.1/api/v1/_health/` 返回 `200`；
   - `celery` & `video_worker`：`gosu coneshare python3 -m celery -A backend inspect ping`；
   - `beat`：`pgrep -f 'celery.*beat'`；
   - `mcp_server`：`127.0.0.1:18999` TCP 端口连通，并通过 `curl --max-time 5` 对 `http://127.0.0.1:18999/mcp/sse` 校验 HTTP 层非 5xx 响应（注：生产默认 `MCP_TRANSPORT=streamable-http`，直接 `GET /mcp/sse` 不会返回 `200` 或会挂起 SSE 长连接，勿盲目断言 `200`；如需更深校验可发送标准 JSON-RPC `initialize` POST 请求）。
4. **镜像架构与运行时断言**：
   - 校验 `docker inspect --format '{{.Architecture}}'` 确认实际拉取架构与当前 runner 一致（`amd64` / `arm64`），并在 `web` 容器内校验 `uname -m` 匹配（`x86_64` / `aarch64`；注：镜像内默认不含 `file` 命令，且 `core-serv` ELF 架构已由 `backend/Dockerfile` 构建期校验覆盖）；
   - 通过 `supervisorctl -c /home/coneshare/runtime/supervisord/supervisord.conf status` 校验 `nginx`、`web`（对应 `web.supervisor.conf` 中的 `[program:web]`，非 `gunicorn`）与 `core-serv` 全部处于 `RUNNING` 状态。
5. **Playwright 生产核心冒烟（直连 Nginx `:80` 的生产静态产物 `frontend/dist`）**：
   - **前置改造**：在 Phase 1 即更新 `e2e/playwright.config.js` 的 `baseURL: process.env.BASE_URL || 'http://localhost:5173'`（当前 `e2e/package-lock.json` 锁定 `@playwright/test@1.56.1`，原生支持 `ubuntu-24.04-arm` 安装与运行 Chromium）；
   - **用例隔离**：新增 `e2e/tests/prod_smoke.spec.js`（兼容开发栈 `:5173` 或通过 `npx playwright test tests/prod_smoke.spec.js` 精确指定运行，复用 `auth.setup.js`）；
   - **冒烟场景**（注：`create_test_data` 仅写入数据库记录、不含物理文件，以下预览/下载步骤均需现上传真实文件）：
     - 登录控制台（校验前端生产 bundle 加载无 console error / chunk 404）；
     - 上传真实 PDF 文档（覆盖 Nginx -> Gunicorn -> `core-serv` 完整上传链路）；
     - PDF 渲染与预览（验证 `poppler-utils` 在双架构容器内工作正常；如需同步验证 `libreoffice`，额外上传一个极简 `.docx` 文件触发转换预览）；
     - 创建并访问公开分享链接（验证前端懒加载 viewer chunk）；
     - 下载含中文/非 ASCII 文件名的文档（验证 Gunicorn 下 RFC 6266 `Content-Disposition` 无 `UnicodeEncodeError`）。

### Phase 2：可选扩展
- 复用 Phase 1 已适配的 `BASE_URL=http://127.0.0.1`，将现有 `e2e/` 核心回归套件（按 tag 筛选，如 `@smoke` / `@prod`）扩展到生产栈上运行；
- 可选启用 `clamav/clamav:stable-debian`（`--profile malware`）在 ARM64 生产栈上验证恶意文件拦截链路。

---

## 4. 免费额度与存储成本控制

- **计算时长（Compute）**：`coneshare/coneshare` 为公开仓库，`ubuntu-24.04`（`amd64`）和 `ubuntu-24.04-arm`（`arm64`）均为 GitHub 免费不限时长标准 runner，**不影响免费套餐**。
- **存储空间（Actions Storage）**：
  - Artifact **仅在 `if: failure()` 时上传**，正常绿灯零存储占用（现有 `nightly-regression` 目前仍为 `if: always()`，实施时可顺手统一改为 `if: failure()`）；
  - `retention-days: 1`；
  - Artifact 命名带架构后缀：`nightly-prod-results-${{ matrix.arch }}-${{ github.run_id }}`，避免双架构 matrix 同名冲突。
- **失败告警 Issue 与权限**：
  - 建议在 workflow 顶层显式声明 `permissions: contents: read` 与 `issues: write`；
  - `if: failure() && github.event_name == 'schedule'` 自动告警时，使用固定标题 `🚨 Nightly Prod Regression Failed [${{ matrix.arch }}]` 先查询已打开的 `ci/nightly` Issue：存在则追加评论记录本次失败日期、镜像 tag、digest 与 run 链接，不存在再新建 Issue，避免连续失败每天重复建单。

---

## 5. 验证清单

- [ ] 通过 `workflow_dispatch` 手动触发 `nightly.yml`（`prod_image_tag: rolling`），确认 `prod-image-regression (amd64)` 与 `prod-image-regression (arm64)` 均全绿通过。
- [ ] 在日志中确认 `arm64` job 实际拉取并运行了 `linux/arm64` 的 `coneshare`、`coneshare-mcp` 和 `core-serv`。
- [ ] 模拟一次断言失败，确认 `if: failure()` 正确收集容器日志与 Playwright trace，artifact 名无冲突，且保留期为 1 天。
- [ ] 观察 GitHub Billing 页面，确认公开仓库 `Billed amount` 保持 `$0` 且 `Actions storage` 维持在低位。
