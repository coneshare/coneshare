# ViewSession 隔离与转发追踪（Phase 1 & Phase 2）方案

**Date:** 2026-12-05  
**Status:** Phase 1 Implemented & Verified (Phase 2 Planned)  
**Related Issues:**
- [`coneshare/coneshare#479`](https://github.com/coneshare/coneshare/issues/479) (Milestone `CE 2.0.0`)

**Scope:**
- **Phase 1（零数据库迁移）**：`backend/sharelinks/views.py`, `frontend/src/components/viewer/DataroomViewer.jsx`, `frontend/src/pages/ShareLinkViewerPage.jsx`, `frontend/src/components/viewer/NDAForm.jsx`, `backend/tests/sharelinks/test_views.py`, `frontend/src/tests/pages/ShareLinkViewerPage.test.jsx`, `frontend/src/tests/components/viewer/DataroomViewer.test.jsx`
- **Phase 2（需数据库迁移）**：`backend/sharelinks/models.py`, `backend/sharelinks/serializers.py`, `backend/sharelinks/views.py`, `frontend/src/pages/ShareLinkViewerPage.jsx`, `frontend/src/components/analytics/ViewSessionsTable.jsx`, `frontend/src/locales/*/translation.json`

---

## 1. 背景与代码现状分析

当前分享链接与 Dataroom 浏览链路存在把 `view_session_id` 暴露在浏览器地址栏并跨会话直接复用的问题：

1. **前端持续将 `view_session_id` 写入地址栏 URL**
   - `frontend/src/components/viewer/DataroomViewer.jsx` 在目录导航、面包屑返回、文档深链改写等 7 处调用 `nextParams.set('view_session_id', viewId)`（lines 742, 799, 815, 1098, 1118, 1433, 1452）。这是早期多页跳转的历史遗留；目前 Dataroom 导航已在同一个 `ShareLinkViewerPage` SPA 实例内完成，`viewId` 一直保留在 React state 中。
   - `frontend/src/pages/ShareLinkViewerPage.jsx`（lines 100, 256-258）和 `frontend/src/components/viewer/NDAForm.jsx`（lines 44-49）直接读取 `searchParams.get('view_session_id')` 并复用。

2. **后端 3 处直接信任请求参数中的 `view_session_id`**
   - `_is_nda_accepted`（`backend/sharelinks/views.py:367-376`）：直接用 `request.query_params.get('view_session_id')` 查询 `NDAAcceptance`，导致不同浏览器打开带 `?view_session_id=<UserA>` 的链接时可直接满足 NDA 校验。
   - `ShareLinkViewDataView`（`backend/sharelinks/views.py:1104-1125`）：当当前会话未记录 `viewer_email` 时，会从 query 中的 `view_session_id` 回退读取原访客的 `viewer_email`，导致水印文本与自动化事件归因串台。
   - `ShareLinkAcceptNDAView`（`backend/sharelinks/views.py:2103-2107`）：优先按 `request.data.get('view_session_id')` 查找并复用 `ViewSession`，而非优先使用服务端 `auth_status.get('view_session_id')`（line 2111）。

3. **为什么拆分为两个阶段**
   - 原 Issue 草案中“通过地址栏 `?view_session_id=` 检测转发”与“建立会话后用 `replaceState` 清理地址栏 `view_session_id`”存在直接冲突：若已清理地址栏，复制链接时无法携带来源标识。
   - 访客会话隔离本质上应依赖服务端 `HttpOnly` 的 Django `request.session`，不需要在前端 `localStorage` 额外维护 `visitor_token`。
   - 将 **Phase 1（会话边界隔离与地址栏清理，零迁移）** 与 **Phase 2（独立只读归因参数实现转发追踪，需迁移 + 分析 UI）** 解耦，可先以最小改动彻底解决会话合并与门禁串台问题，再按需推进转发分析能力。

---

## 2. Phase 1：ViewSession 隔离与地址栏清理（推荐优先实施，零数据库迁移）

### 2.1 后端改动（`backend/sharelinks/views.py`）
1. **在 `ViewSessionViewSet.perform_create` 绑定服务端 session**
   - 创建 `ViewSession` 后，将 `str(view_session.id)` 写入 `request.session['authorized_share_links'][str(share_link.id)]['view_session_id']`（与 `ShareLinkAcceptNDAView:2177` 保持一致）。
2. **收口 `_is_nda_accepted`（lines 351-378）**
   - 移除对未绑定 `request.query_params.get('view_session_id')` 的回退校验；仅依赖服务端 `auth_status` 中的 `nda_accepted_version`、`viewer_email` 及 `auth_status.get('view_session_id')`。
3. **收口 `ShareLinkViewDataView`（lines 1104-1125）**
   - 仅从 `auth_status.get('view_session_id')` 解析当前访客的 `view_session` 与 `viewer_email`，不再信任 URL query 中属于其他浏览器的 `view_session_id`。
4. **收口 `ShareLinkAcceptNDAView`（lines 2087-2118）**
   - 忽略外部传入的任意 `request.data.get('view_session_id')`，仅复用服务端 `auth_status.get('view_session_id')`，不存在时为当前访客新建独立 `ViewSession`。

### 2.2 前端改动
1. **`frontend/src/components/viewer/DataroomViewer.jsx`**
   - 删除 7 处向浏览器地址栏写入 `view_session_id` 的 `nextParams.set('view_session_id', viewId)`。
   - API 请求参数（如 `handleDownloadDocument`、`recordDataroomVisit`、`downloadDataroomFolder`、Q&A 请求）继续使用内存中的 `viewId`，不受影响。
2. **`frontend/src/pages/ShareLinkViewerPage.jsx`**
   - 停止从 URL `searchParams` 盲目采纳 `view_session_id`。
   - 使用 `sessionStorage` 按 `slug` 持久化当前标签页的 `viewId`（例如 `coneshare_view_session_${slug}`），保证同标签页 F5 刷新与 Dataroom 内部跳转继续复用同一个 `ViewSession`。
   - 页面挂载时若地址栏存在历史遗留的 `view_session_id` / `dataroom_visit_id` query 参数，使用 `window.history.replaceState` 清理。
3. **`frontend/src/components/viewer/NDAForm.jsx`**
   - 停止从 `searchParams` 读取并提交 `view_session_id`；交由后端基于 `request.session` 解析或创建 `ViewSession` 并在响应中返回 `view_session_id`。

### 2.3 Phase 1 测试与验收标准
- **后端（`backend/tests/sharelinks/test_views.py`）**：
  - 访客 B 携带访客 A 的 `?view_session_id=<UserA>` 访问受 NDA 保护的链接时，仍必须独立完成 NDA 确认。
  - 访客 B 携带访客 A 的 `?view_session_id=<UserA>` 访问 `/view-data/` 时，不会继承访客 A 的 `viewer_email`（水印与事件载荷隔离）。
  - `ViewSessionViewSet.create` 正确在 `request.session['authorized_share_links'][link_id]` 写入 `view_session_id`。
- **前端（`ShareLinkViewerPage.test.jsx`、`DataroomViewer.test.jsx`）**：
  - Dataroom 目录切换、文档切换、面包屑导航后的 URL 不再包含 `view_session_id`。
  - 同标签页刷新可从 `sessionStorage` 恢复 `viewId`；打开带旧参数 `?view_session_id=...` 的链接时不会复用该 ID，并会清理地址栏。

### 2.4 后续收口项（Phase 1.5 — 其余接受客户端 `view_session_id` 的接口，零迁移）
Phase 1 已阻断 `view_session_id` 进入地址栏并收口门禁与 `/view-data/` 路径，正常转发不会再泄露会话 ID。其余仍从 query/body 读取 `view_session_id` 的接口不涉及内容门禁绕过，但若有人转发历史带参链接或复制下载直链，仍可能造成统计归因或匿名 Q&A 会话串台，建议按优先级分批收口：

1. **3 个下载接口（优先）**：
   - `ShareLinkFileDownloadView`（`backend/sharelinks/views.py:2969`）、`DataroomFolderDownloadView`（`views.py:3184`）、`DataroomDownloadAllView`（`views.py:3297`）改为只从服务端 `auth_status.get('view_session_id')` 解析会话，避免将 `downloaded_at`、`DataroomVisit` 及 `document_downloaded` 通知错误归因到他人会话。
   - 同步移除前端下载 `<a href>` 上拼接的 `view_session_id` 参数，并更新对应下载单测 fixtures。
2. **公开 Q&A 接口（次优先，仅影响未开启邮箱门禁的链接）**：
   - `_get_authorized_qna_view_session`（`views.py:682-716`）在已开启邮箱门禁/allowlist 时已有 `verified_email == session_email` 校验；在未开启邮箱门禁的链接上补充校验 `auth_status.get('view_session_id') == str(view_session.id)`（同步更新 `test_qna_views.py` fixtures）。
3. **遥测打点接口（低优先级，仅统计归因）**：
   - `RecordPageView`（`views.py:3735`）、`RecordLinkClickView`（`views.py:3801`）、`ViewSessionViewSet.record_visit`（`views.py:3496`）补充校验传入 `view_session` 与服务端 `auth_status.get('view_session_id')` 一致（同步更新直接通过 ORM 构造 `ViewSession` 的历史单测）。

---

## 3. Phase 2：转发追踪 Forward Tracking（独立增强，需数据库迁移）

### 3.1 核心设计原则：解耦“会话凭证”与“只读归因标识”
- **`view_session_id`（会话凭证）**：仅在内存 / `sessionStorage` / 服务端 `request.session` 中流转，**绝不放进地址栏 URL**。
- **`?ref=<token>`（只读归因参数）**：仅用于记录“本次访问由谁转发”，**绝不参与**密码、邮箱、NDA、水印身份或遥测写入归并。

### 3.2 数据模型（`backend/sharelinks/models.py`，已定案：方案 A）
- 不新建独立表，直接在 `ViewSession` 上新增 2 个可空字段和 1 个防自引用约束（由维护者按仓库规范手动执行 `makemigrations` / `migrate`）：
  ```python
  forwarded_from = models.ForeignKey(
      'self',
      null=True,
      blank=True,
      on_delete=models.SET_NULL,
      related_name='forwarded_sessions',
  )
  # Nullable unique token so existing rows and rolled-back images can insert NULL cleanly
  referral_token = models.CharField(
      max_length=16,
      null=True,
      blank=True,
      unique=True,
  )
  ```
  并在 `ViewSession.Meta.constraints` 中增加数据库层防自引用兜底：
  ```python
  models.CheckConstraint(
      condition=~Q(forwarded_from=F('id')),
      name='viewsession_no_self_forward',
  )
  ```
- **设计要点**：
  - `referral_token` 在新建 `ViewSession` 时于应用层用 `secrets.token_urlsafe(9)` 生成（12 字符 URL 安全短串，约 72 bit 熵），避免暴露 `ViewSession` 主键且不依赖 `SECRET_KEY`。
  - 两列均设为 `null=True, blank=True`（`referral_token` 不使用 `default=''`）：SQL `UNIQUE` 允许多个 `NULL`，历史老数据无需全表回填，且回滚至旧镜像时写入 `NULL` 不会触发唯一键冲突。
  - 索引复用 `ForeignKey` 默认单列索引与 `referral_token` 唯一索引即可，暂无需额外复合索引。
  - 不冗余 `forwarded_from_email`、`root_session` 或 `forward_depth`：列表查询通过 `select_related('forwarded_from')` 读取来源邮箱；无单独删除 `ViewSession` 的业务入口；后续若需多跳传播树可在内存按 `share_link` 会话列表组装。

### 3.3 后端归因逻辑
- `ViewSessionViewSet.create`（及 `ShareLinkAcceptNDAView` 新建 `ViewSession` 时）接收可选的 `ref` 参数：
  - 通过 `ViewSession.objects.filter(referral_token=ref, share_link=share_link).first()` 解析来源 `ViewSession`，自动校验同 `share_link` 归属。
  - 校验来源会话 `id` 不等于当前浏览器的 `auth_status.get('view_session_id')`（防止自引用或刷新误判为转发）。
  - 仅在新建 `ViewSession` 时一次性写入 `forwarded_from`（后续不可修改，避免出现环路）；`ref` 缺失、无效或校验不通过时静默忽略（`forwarded_from=None`），不影响正常访问。

### 3.4 前端归因交互（已定案：方式 A — 地址栏透传 `?ref=<token>`）
- **首次访问（访客 A）**：点开干净链接 `/view/<slug>` → 通过门禁并创建 `ViewSession`（`POST /api/v1/view-sessions/` 或 `POST /api/v1/links/{slug}/accept-nda/`）→ 后端返回 A 的 `referral_token`（`<tokenA>`）→ 前端用 `replaceState`（`setSearchParams(..., { replace: true })`）将地址栏更新为 `?ref=<tokenA>`，并随 `viewId` 同步保存在 `sessionStorage`。
- **转发访问与多跳归因（`A -> B -> C`）**：访客 B 打开携带 `?ref=<tokenA>` 的链接 → 门禁认证期间保留 URL 中的 `ref`（若走邮箱验证链接，可在 `request-access` 时一并暂存或透传 `ref`）→ 创建 B 自己的 `ViewSession` 时提交 `ref=<tokenA>` → 后端校验并写入 `forwarded_from` 后返回 `<tokenB>` → 前端用 `replaceState` 将地址栏替换为 `?ref=<tokenB>`。
- **Dataroom 与边界处理**：
  - `DataroomViewer` 在目录切换、文档切换、面包屑导航时保留当前 `ref` 参数。
  - `previewToken` 预览模式下不写入 `?ref=`。
  - 同标签页刷新直接从 `sessionStorage` 恢复会话不重建；同浏览器新标签页打开自带的 `?ref=` 时由后端 `source.id != auth_status['view_session_id']` 防止自引用。

### 3.5 分析报表展示（`ViewSessionsTable`）
- 优先采用**扁平列表 + `Forwarded from <email / Anonymous>` Badge**（可附带 tooltip 展示来源会话信息），避免引入复杂的嵌套树形表格（嵌套树会显著增加分页、排序以及现有“展开页级阅读时长”子行的交互复杂度）。
- 所有新增文案同步补齐 6 套语言包（`frontend/src/locales/*/translation.json`），遵循 `docs/tech_stack_guidelines.md` Rule 7 与 Rule 10（禁止 `t()` 内联 `defaultValue`）。

---

## 4. 实施检查清单（Checklist）

### Phase 1（零迁移）
- [x] `backend/sharelinks/views.py`：`ViewSessionViewSet.perform_create` 写入服务端 session 的 `view_session_id`
- [x] `backend/sharelinks/views.py`：`_is_nda_accepted`、`ShareLinkViewDataView`、`ShareLinkAcceptNDAView` 收口到服务端 session
- [x] `frontend/src/components/viewer/DataroomViewer.jsx`：移除地址栏 `view_session_id` 写入
- [x] `frontend/src/pages/ShareLinkViewerPage.jsx` & `NDAForm.jsx`：改用 `sessionStorage` 恢复同标签页会话并清理旧 URL 参数
- [x] 补齐后端 pytest 与前端 Vitest 回归测试

### Phase 1.5（后续会话绑定收口，零迁移）
- [ ] 3 个下载接口改为仅使用服务端 `auth_status.get('view_session_id')`，并移除前端下载直链中的 `view_session_id`
- [ ] `_get_authorized_qna_view_session` 在无邮箱门禁链接上校验 `auth_status.get('view_session_id')`
- [ ] `RecordPageView`、`RecordLinkClickView`、`ViewSessionViewSet.record_visit` 校验服务端 `auth_status.get('view_session_id')`

### Phase 2（转发追踪）
- [ ] `ViewSession` 新增 `forwarded_from`、`referral_token` 及 `viewsession_no_self_forward` 约束，由维护者生成并执行迁移
- [ ] `ViewSessionViewSet.create` 实现只读 `ref` 校验与 `forwarded_from` 记录
- [ ] 前端实现方式 A（`?ref=<token>` 读取、提交与 `replaceState` 替换，并兼容 Dataroom 导航与 `previewToken` 排除）
- [ ] `ViewSessionsTable` 增加 `Forwarded from` 标签与 6 语言 i18n 文案
- [ ] 补齐多跳转发、自引用防护与 UI 测试
