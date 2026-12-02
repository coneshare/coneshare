# Multi-Arch Docker Images (linux/amd64 & linux/arm64) 发布方案

**Date:** 2026-12-01  
**Status:** Implemented (Pending CI & ARM64 Verification)  
**Related Issues:**
- [`coneshare/coneshare#523`](https://github.com/coneshare/coneshare/issues/523) (Milestone `CE 1.12.0`)
- [`coneshare/coneshare-compose#21`](https://github.com/coneshare/coneshare-compose/issues/21)

**Scope:** `docker-bake.hcl`, `core/Dockerfile`, `frontend/Dockerfile`, `backend/Dockerfile`, `Makefile`, `.github/workflows/_docker-publish.yml`, `.github/workflows/build-ci.yml`, `.github/workflows/release.yml`（以及 `coneshare-compose` 端验证与兼容性微调）

---

## 1. 背景与核心技术坑点

目前 Coneshare 官方在 Docker Hub 仅发布 `linux/amd64` 架构镜像，导致 OCI Ampere、Hetzner ARM、AWS Graviton 以及 Apple Silicon 等 ARM64 环境无法直接通过 `coneshare-compose` 拉取官方镜像开箱运行。

在改造为 `linux/amd64` + `linux/arm64` 双架构发布前，必须显式规避以下核心技术坑点：

1. **`backend/Dockerfile:1-5` 依赖本地临时镜像标签**
   - `backend/Dockerfile` 开头通过 `FROM coneshare-core:latest AS core-serv` 和 `FROM coneshare-frontend:latest AS frontend` 引用了 `Makefile` (`make dist`) 先行构建到本机 Docker daemon 的单架构临时镜像。
   - 若直接切换为 `docker buildx build --platform linux/amd64,linux/arm64`（`docker-container` 驱动），BuildKit 无法从本机 daemon 跨架构解析这两个临时标签，也无法为 `arm64` 自动匹配对应的 `core` 二进制。
2. **两个镜像、两条发布链路必须同步支持双架构**
   - `coneshare-compose/docker-compose.yaml` 同时依赖 `conesharedev/coneshare`（`web` / `celery` / `video_worker` / `beat`）和 `conesharedev/coneshare-mcp`（`mcp_server`）。如果遗漏 `coneshare-mcp`，ARM64 宿主机拉取部署仍会失败。
   - `:rolling`（`.github/workflows/build-ci.yml`）和 `:<version>`（`.github/workflows/release.yml`）两条发布链路都需要同步切换，避免只有其中一个 tag 支持双架构。
3. **重型依赖不适合在单台 `amd64` runner 上用 QEMU 模拟构建 `arm64`**
   - `backend/Dockerfile` 安装了 `libreoffice`、`ffmpeg`、`poppler-utils`、`fonts-noto-cjk` 以及全套 `pip install -r requirements.txt`。在 QEMU 模拟环境下构建 `arm64` 通常耗时 20–40+ 分钟，且容易触发 OOM 或超时。
4. **现有运行时对 `arm64` 已经具备良好基础**
   - `backend/Dockerfile` 的 `gosu` 下载与校验已经内置 `amd64` 与 `arm64` 双架构 SHA256。
   - `backend/docker.dist/build/entrypoint.py` 与 `backend/requirements.txt` 不含 `amd64` 硬编码。
   - `coneshare-compose/install/detect-platform.sh` 与 `coneshare-compose/docker-compose.yaml` 均已预留 `DOCKER_PLATFORM`。

---

## 2. 架构选型（方案一：`docker-bake.hcl` + 原生双架构 Runner + Manifest 合并）

采用 **`docker-bake.hcl` + GitHub Actions 原生双架构 Runner Matrix（`ubuntu-latest` + `ubuntu-24.04-arm`）+ `docker buildx imagetools create` 合并 Manifest** 的组合架构：

```text
build-ci.yml (:rolling) / release.yml (:{version})
  └─▶ _docker-publish.yml (workflow_call)
        ├─▶ build-and-push-arch [ubuntu-latest / linux/amd64]
        │     docker buildx bake (core + frontend -> coneshare, mcp)
        │     push-by-digest ──▶ Artifact: digests-amd64
        │
        ├─▶ build-and-push-arch [ubuntu-24.04-arm / linux/arm64]
        │     docker buildx bake (core + frontend -> coneshare, mcp)
        │     push-by-digest ──▶ Artifact: digests-arm64
        │
        └─▶ merge-manifests [ubuntu-latest]
              docker buildx imagetools create + inspect
              ├─▶ Docker Hub: conesharedev/coneshare:{tag}     (linux/amd64 + linux/arm64)
              └─▶ Docker Hub: conesharedev/coneshare-mcp:{tag} (linux/amd64 + linux/arm64)
```

该方案同时兼顾三项收益：
- **CI 零 QEMU 极速构建**：GitHub 公开仓库免费提供原生 `ubuntu-24.04-arm` runner，双架构并行构建，总耗时与当前单架构接近。
- **不污染 Docker Hub 标签**：各架构 runner 通过 `push-by-digest=true` 推送纯 digest，最后由 `merge-manifests` 合成正式的 multi-arch manifest index，不会残留 `-amd64` / `-arm64` 临时 tag。
- **本地与 CI 统一且向下兼容**：通过 `docker-bake.hcl` 的 named `contexts` 串起 `core`、`frontend` 与 `backend`，无需破坏 `backend/Dockerfile` 与现有 `make dist`，同时本地开发机（Apple Silicon / Intel）也能用 `docker buildx bake` 一键构建单/双架构镜像。

---

## 3. 详细改动清单

### 3.1 新增根目录 `docker-bake.hcl`

在仓库根目录新增 `docker-bake.hcl`，利用 BuildKit named context 精确匹配 `backend/Dockerfile` 中的 `FROM coneshare-core:latest` 与 `FROM coneshare-frontend:latest`（因此 `backend/Dockerfile` 无需改动 `FROM` 阶段结构即可同时兼容 `make dist` 与 `docker buildx bake`）：

```hcl
variable "APP_VERSION" {
  default = "dev"
}

variable "GIT_SHA" {
  default = "unknown"
}

variable "IMAGE_REGISTRY" {
  default = "conesharedev"
}

variable "IMAGE_TAG" {
  default = "latest"
}

group "default" {
  targets = ["coneshare", "mcp"]
}

group "publish" {
  targets = ["coneshare", "mcp"]
}

target "core" {
  context    = "./core"
  dockerfile = "Dockerfile"
  tags       = ["coneshare-core:latest"]
}

target "frontend" {
  context    = "./frontend"
  dockerfile = "Dockerfile"
  args = {
    VITE_APP_VERSION = APP_VERSION
    VITE_GIT_SHA     = GIT_SHA
  }
  tags = ["coneshare-frontend:latest"]
}

target "coneshare" {
  context    = "./backend"
  dockerfile = "Dockerfile"
  contexts = {
    "coneshare-core:latest"     = "target:core"
    "coneshare-frontend:latest" = "target:frontend"
  }
  tags      = ["${IMAGE_REGISTRY}/coneshare:${IMAGE_TAG}"]
  platforms = ["linux/amd64", "linux/arm64"]
}

target "mcp" {
  context    = "./mcp-server"
  dockerfile = "Dockerfile"
  tags       = ["${IMAGE_REGISTRY}/coneshare-mcp:${IMAGE_TAG}"]
  platforms  = ["linux/amd64", "linux/arm64"]
}
```

> 说明：当 `coneshare` 以某个目标平台（如 `linux/arm64`）构建时，BuildKit 会将目标平台自动透传给 `target:core` 和 `target:frontend`。

### 3.2 优化 `core/Dockerfile` 与 `frontend/Dockerfile` 支持 `$BUILDPLATFORM` 加速

- **`core/Dockerfile`**：将构建阶段改为原生交叉编译，最终运行阶段按目标平台拉取 `alpine:latest`：
  ```dockerfile
  # ---- Build Stage ----
  FROM --platform=$BUILDPLATFORM golang:1.26-alpine AS builder
  ARG TARGETOS
  ARG TARGETARCH

  WORKDIR /app

  COPY go.mod go.sum ./
  RUN go mod download

  COPY . .

  RUN CGO_ENABLED=0 GOOS=${TARGETOS:-linux} GOARCH=${TARGETARCH} go build -v -o /app/server .

  # ---- Final Stage ----
  FROM alpine:latest
  WORKDIR /app
  COPY --from=builder /app/server .
  CMD ["./server"]
  ```
  - 向下兼容性：`FROM --platform=$BUILDPLATFORM` 依赖 BuildKit（最低要求 Docker 23+，或旧版本手动设置 `DOCKER_BUILDKIT=1`）。BuildKit 自动注入 `BUILDPLATFORM` / `TARGETOS` / `TARGETARCH`；即便在未注入 `TARGETARCH` 的环境下，`GOARCH=` 为空也会默认使用宿主机架构，因此现有 `make dist` 保持完全兼容。

- **`frontend/Dockerfile`**：将构建阶段改为：
  ```dockerfile
  FROM --platform=$BUILDPLATFORM node:22-alpine AS builder
  ```
  - `frontend` 产物 `/app/dist` 为纯静态 HTML/JS/CSS，与 CPU 架构无关。本地跨架构 `docker buildx bake` 时只需在宿主机原生编译一次，避免 QEMU 跑 Node.js。

### 3.3 `Makefile` 新增本地多架构辅助 target（保留原 `dist` 不变）

- **保留现有 `make dist` 原样不动**，避免影响既有本地习惯和脚本。
- 新增 `dist.bake` target（默认按当前宿主机平台 `--load` 到本地 Docker daemon，便于本地快速验证 `docker-bake.hcl`）：
  ```makefile
  .PHONY: dist.bake
  dist.bake:
  	APP_VERSION=$(APP_VERSION) GIT_SHA=$(GIT_SHA) docker buildx bake --set '*.platform=' --load publish
  ```
- 在注释中附带本地多架构交叉构建参考命令（例如 `APP_VERSION=dev GIT_SHA=$(git rev-parse --short=10 HEAD) docker buildx bake --print publish`）。

### 3.4 新增复用工作流 `.github/workflows/_docker-publish.yml` (`workflow_call`)

抽离公共构建与发布逻辑，供 `build-ci.yml` 和 `release.yml` 共同调用：

- **Inputs**：
  - `image_tag` (`string`, required)：目标 tag（如 `rolling` 或 `1.12.0`）
  - `app_version` (`string`, required)：注入前端的 `VITE_APP_VERSION`（如 `rolling` 或 `1.12.0`）
  - `git_sha` (`string`, required)：源码 commit SHA（在工作流内统一截断为 10 位 short SHA）
  - `checkout_ref` (`string`, required: false, default: `""`)：检出 ref（`release.yml` 传入 `${{ github.event.release.tag_name }}`，`build-ci.yml` 留空默认当前触发 ref）
- **Secrets**：
  - `DOCKERHUB_USERNAME` (required)
  - `DOCKERHUB_TOKEN` (required)

#### Job 1: `build-and-push-arch`
- **Matrix**：
  - `{ arch: amd64, platform: linux/amd64, runner: ubuntu-latest }`
  - `{ arch: arm64, platform: linux/arm64, runner: ubuntu-24.04-arm }`
- **关键步骤**：
  1. `actions/checkout@v4`（`ref: ${{ inputs.checkout_ref }}`）
  2. `docker/setup-buildx-action@v3`（创建 `docker-container` driver，支持 `push-by-digest` 及跨 target `contexts`）
  3. `docker/login-action@v3`（登录 Docker Hub）
  4. 执行 `docker buildx bake` 构建 `publish` group（显式作用于 `coneshare` 与 `mcp`，不把 `push=true` 误施加到中间目标 `core`/`frontend`）：
     - `APP_VERSION=${{ inputs.app_version }}`、`IMAGE_REGISTRY=conesharedev`、`IMAGE_TAG=${{ inputs.image_tag }}`
     - `GIT_SHA=${SHORT_SHA}`（10 位截断）
     - `--set coneshare.platform=${TARGET_PLATFORM}`、`--set mcp.platform=${TARGET_PLATFORM}`
     - `--set coneshare.output=type=image,push-by-digest=true,name-canonical=true,push=true`
     - `--set mcp.output=type=image,push-by-digest=true,name-canonical=true,push=true`
     - **显式关闭 provenance / sbom attestations**：已在 `docker-bake.hcl` 的 `coneshare` / `mcp` target 中配置 `attest = ["type=provenance,disabled=true", "type=sbom,disabled=true"]`，确保老版本 Docker/Podman 自托管环境兼容且 manifest index 清爽无 `unknown/unknown` 条目
     - **默认不开启 Docker `type=gha` 层缓存**：公开仓库的双架构原生 runner 免费且并行构建仅需数分钟，关闭 Docker 层缓存可避免 `libreoffice` / `fonts-noto-cjk` / `ffmpeg` 双架构缓存占用仓库 10 GB Actions Cache 上限、挤掉 `build-ci.yml` 的 `pip` / `npm` 缓存（如需提速后续可按需启用 `mode=min`）
     - `--metadata-file /tmp/bake-meta.json`
  5. 从 `/tmp/bake-meta.json` 提取 digest 并校验非空：
     ```bash
     mkdir -p /tmp/digests
     jq -er '.coneshare["containerimage.digest"]' /tmp/bake-meta.json > /tmp/digests/coneshare.digest
     jq -er '.mcp["containerimage.digest"]' /tmp/bake-meta.json > /tmp/digests/mcp.digest
     ```
  6. 使用 `actions/upload-artifact@v4` 上传 `/tmp/digests` 为 `digests-${{ matrix.arch }}`（`retention-days: 1`）。

#### Job 2: `merge-manifests`
- `needs: build-and-push-arch`，`runs-on: ubuntu-latest`
- **关键步骤**：
  1. `actions/download-artifact@v4` 下载 digest 工件（显式指定 `path: /tmp/digests` 与 `pattern: digests-*`，保持默认 `merge-multiple: false`，使产物分别落在 `/tmp/digests/digests-amd64/` 和 `/tmp/digests/digests-arm64/`）
  2. `docker/setup-buildx-action@v3`
  3. `docker/login-action@v3`
  4. 合并并推送多架构 manifest：
     ```bash
     docker buildx imagetools create \
       -t "conesharedev/coneshare:${IMAGE_TAG}" \
       "conesharedev/coneshare@$(cat /tmp/digests/digests-amd64/coneshare.digest)" \
       "conesharedev/coneshare@$(cat /tmp/digests/digests-arm64/coneshare.digest)"

     docker buildx imagetools create \
       -t "conesharedev/coneshare-mcp:${IMAGE_TAG}" \
       "conesharedev/coneshare-mcp@$(cat /tmp/digests/digests-amd64/mcp.digest)" \
       "conesharedev/coneshare-mcp@$(cat /tmp/digests/digests-arm64/mcp.digest)"
     ```
  5. 断言校验两个镜像的 manifest 同时包含 `linux/amd64` 与 `linux/arm64`：
     ```bash
     for img in "conesharedev/coneshare:${IMAGE_TAG}" "conesharedev/coneshare-mcp:${IMAGE_TAG}"; do
       manifest=$(docker buildx imagetools inspect "$img")
       echo "$manifest"
       echo "$manifest" | grep -q "linux/amd64"
       echo "$manifest" | grep -q "linux/arm64"
     done
     ```

### 3.5 更新 `.github/workflows/build-ci.yml`、`.github/workflows/release.yml` 与 `backend/Dockerfile` 轻量架构校验

- **`.github/workflows/build-ci.yml`**：
  - 在顶层新增并发控制，确保 `main` 分支 push 从单测到 `:rolling` 发布严格串行（防止连续合并时旧提交覆盖新 `:rolling`），同时在 PR 连续推送时自动取消旧 run：
    ```yaml
    concurrency:
      group: build-ci-${{ github.ref }}
      cancel-in-progress: ${{ github.event_name == 'pull_request' }}
    ```
  - 保留 `build-and-push` 原有的 `needs: [detect-changes, test-backend, test-frontend, test-mcp]` 与 `if:` 条件不变。
  - 将内联 `steps` 替换为调用复用工作流：
    ```yaml
    build-and-push:
      needs: [detect-changes, test-backend, test-frontend, test-mcp]
      if: |
        always() &&
        github.event_name == 'push' &&
        github.ref == 'refs/heads/main' &&
        needs.detect-changes.result == 'success' &&
        (needs.test-backend.result == 'success' || needs.test-backend.result == 'skipped') &&
        (needs.test-frontend.result == 'success' || needs.test-frontend.result == 'skipped') &&
        (needs.test-mcp.result == 'success' || needs.test-mcp.result == 'skipped')
      uses: ./.github/workflows/_docker-publish.yml
      with:
        image_tag: rolling
        app_version: rolling
        git_sha: ${{ github.sha }}
      secrets: inherit
    ```

- **`.github/workflows/release.yml`**：
  - 新增轻量 `prepare` job（`runs-on: ubuntu-latest`），checkout release tag 并输出 `clean_version`（去掉 `v` 前缀，如 `v1.12.0` -> `1.12.0`）和 `short_sha`。
  - `tag-and-push-docker-image` job（`needs: prepare`）改为调用 `uses: ./.github/workflows/_docker-publish.yml`：
    - `image_tag: ${{ needs.prepare.outputs.clean_version }}`
    - `app_version: ${{ needs.prepare.outputs.clean_version }}`
    - `git_sha: ${{ needs.prepare.outputs.short_sha }}`
    - `checkout_ref: ${{ github.event.release.tag_name }}`
    - `secrets: inherit`
  - 保持下游 `update-compose-repository` 的 `needs: tag-and-push-docker-image` 不变，且维持现有 tag 策略（仅发布 `:$CLEAN_VERSION`，不改动 `:latest` 策略）。

- **`backend/Dockerfile` 构建期轻量架构校验（< 1 秒）**：
  - 在复制 `core-serv` 并设置权限后，新增 `RUN gosu --version` 与 `python3` 读取 `core-serv` ELF 头（校验 `e_machine` 匹配当前目标平台 `x86_64` / `aarch64`），在镜像推送前以近零开销拦截架构错配；完整双架构生产栈运行态冒烟与回归测试交由 [`nightly_prod_image_multi_arch_regression_plan.md`](./nightly_prod_image_multi_arch_regression_plan.md) 在 `nightly.yml` 中覆盖。

### 3.6 `coneshare-compose` 端检查项（按需微调）

- **`coneshare-compose/docker-compose.yaml`**：
  - `web`、`celery`、`video_worker`、`beat`（均继承 `coneshare_defaults`）和 `mcp_server` 均已配置 `platform: ${DOCKER_PLATFORM:-}`，发布双架构 manifest 后无需修改即可自动拉取宿主机对应架构。
  - 上游依赖 `postgres:14-bullseye` 与 `redis:6.2.14-alpine` 均原生提供 `linux/amd64` 和 `linux/arm64` 镜像。
- **`coneshare-compose/install/detect-platform.sh`**：
  - 当前仅匹配 `x86_64` 与 `aarch64`；建议顺手兼容 `arm64`（部分 Docker 发行版或环境可能返回 `arm64` 而非 `aarch64`）：
    ```bash
    elif [[ "$DOCKER_ARCH" = "aarch64" || "$DOCKER_ARCH" = "arm64" ]]; then
      export DOCKER_PLATFORM="linux/arm64"
    ```

---

## 4. 风险、注意事项与回滚策略

| 风险 / 注意事项 | 应对措施 |
|---|---|
| **`ubuntu-24.04-arm` 仅对公开仓库免费** | `coneshare/coneshare` 为公开仓库可直接使用。若私有 fork 未开通 ARM runner，可复用同一份 `docker-bake.hcl`，改为单 runner + `docker/setup-qemu-action@v3` + `--set *.platform=linux/amd64,linux/arm64` 作为回退方案。 |
| **GitHub Actions Cache 10GB 仓库上限** | `coneshare` 镜像包含 `libreoffice`、`fonts-noto-cjk` 和 `ffmpeg`，因此默认关闭 Docker `type=gha` 层缓存，将 10 GB Actions Cache 额度完全保留给 `build-ci.yml` 的 `pip` / `npm` 缓存；若后续确需开启，建议从 `mode=min` 起步。 |
| **Docker Hub Token 权限** | 确认仓库 Secrets 中的 `DOCKERHUB_TOKEN` 对 `conesharedev/coneshare` 与 `conesharedev/coneshare-mcp` 均拥有 **Read & Write** 权限（`push-by-digest` 与 `imagetools create` 均需要写权限）。 |
| **回滚策略** | 若双架构构建或 manifest 合并出现异常，可随时将 `build-ci.yml` / `release.yml` 切回原有 `make dist` 单架构步骤，或在 `_docker-publish.yml` 中临时仅保留 `amd64` matrix，不会影响任何已发布的历史 tag。 |

---

## 5. 验证与发布检查清单

### 5.1 本地验证（Apple Silicon / Docker Buildx）
- [ ] `docker buildx bake --print publish` 校验 `docker-bake.hcl` 语法以及展开后的 `contexts`、`args`、`tags`、`platforms`。
- [ ] `docker buildx bake --set '*.platform=linux/arm64' --load publish` 验证本机 `arm64` 镜像构建成功。
- [ ] 检查镜像架构：`docker run --rm --platform linux/arm64 --entrypoint uname conesharedev/coneshare:latest -m` 确认为 `aarch64`（注：`python:3.12-slim-bookworm` 默认不含 `file` 命令，`/home/coneshare/app/core-serv` 的 ELF 架构已由 `backend/Dockerfile` 构建期校验覆盖）。
- [ ] 运行一次 `make dist` 确认传统本地构建链路未被破坏。

### 5.2 CI 与 Docker Hub 验证（合入 `main` 触发 `:rolling` 后）
- [ ] `docker buildx imagetools inspect conesharedev/coneshare:rolling` 确认同时包含 `linux/amd64` 和 `linux/arm64`，且无多余 `unknown/unknown` attestation 条目。
- [ ] `docker buildx imagetools inspect conesharedev/coneshare-mcp:rolling` 确认同时包含 `linux/amd64` 和 `linux/arm64`。

### 5.3 `coneshare-compose` 端到端验证（ARM64 宿主机：Apple Silicon / OCI Ampere）
- [ ] `docker pull --platform linux/arm64 conesharedev/coneshare:rolling` 与 `docker pull --platform linux/arm64 conesharedev/coneshare-mcp:rolling` 均拉取成功。
- [ ] 通过 `coneshare-compose` 启动全栈，确认 `web`（`http://127.0.0.1/api/v1/_health/`）、`core-serv`、`celery`、`video_worker`、`beat`、`mcp_server` 全部健康（`healthy`）。
- [ ] 冒烟验证：上传文档（验证 `core-serv`）、PDF 预览渲染（验证 `poppler-utils` / `libreoffice`）、分享链接访问正常。

### 5.4 Issue 收尾
- [ ] 在 [`coneshare/coneshare-compose#21`](https://github.com/coneshare/coneshare-compose/issues/21) 回复通知 `@mortenh77` 测试 `conesharedev/coneshare:rolling` 与 `conesharedev/coneshare-mcp:rolling`。
- [ ] `CE 1.12.0` 正式发版验证 `release.yml` 双架构 tag 后，关闭 `#523` 与 `#21`。
