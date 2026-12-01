# 🚀 Gemini Custom Apps MCP Integration & Text Document Archiving — Design & Implementation Plan

> **Status:** Draft / Planned (Todo)  
> **Related Issue:** [#480](https://github.com/coneshare/coneshare/issues/480)  
> **Target Endpoint:** `https://app.coneshare.com/mcp/sse` (Note: `MCP_TRANSPORT=streamable-http` on default `MCP_PATH=/mcp/sse`; consider aliasing `/mcp` for Streamable HTTP clarity)  
> **Goal:** Connect Google Gemini Custom Apps (Custom Connections via MCP) — as well as Claude.ai Custom Connectors and ChatGPT Remote MCP — to Coneshare's public cloud MCP server via OAuth 2.1 (PKCE), enabling users to save AI-generated text/Markdown directly into Personal Documents or Datarooms, optionally create tracked share links, and query visitor reading analytics through natural language.

---

## 1. 📌 Overview & Target User Experience

Google Gemini supports **Custom Apps** (powered by the Model Context Protocol, MCP; official doc: [support.google.com/gemini/answer/17209137](https://support.google.com/gemini/answer/17209137)).

Rather than forcing every conversation archive into a newly created Dataroom with automatic share-link side effects, the MCP layer should expose a **clean, composable text-upload primitive (`create_text_document`)** that defaults to **Personal Documents** and composes naturally with existing Dataroom (`list_datarooms`, `create_dataroom`, `add_content_to_dataroom`) and Share Link (`create_share_link`) tools:

```text
+--------------------------------------------------------------------------------------------------------+
|                         CASE A: SAVE TO PERSONAL DOCUMENTS (DEFAULT WORKFLOW)                          |
|                                                                                                        |
|  User: "把今天的产品设计讨论总结成 Markdown，存到我 Coneshare 个人文档的 Notes/2026 目录。"               |
|                                                                                                        |
|  Gemini: [Calling MCP Tool: create_text_document]                                                      |
|          -> file_name: "2026-11-11_产品设计讨论.md", path: "Notes/2026", content_type: "text/markdown"  |
|                                                                                                        |
|  Gemini Response: "已保存到您的个人文档目录 `Notes/2026/2026-11-11_产品设计讨论.md`。"                    |
+--------------------------------------------------------------------------------------------------------+

+--------------------------------------------------------------------------------------------------------+
|                         CASE B: SAVE + ATTACH TO DATAROOM + TRACKED SHARE LINK                         |
|                                                                                                        |
|  User: "总结今天与红杉资本的投后复盘，归档到 Coneshare 的 '2026 融资尽调' 数据室，并生成带水印的分享链接。" |
|                                                                                                        |
|  Gemini: 1. [list_datarooms(name="2026 融资尽调")] -> locates existing dataroom ID (or creates one)      |
|          2. [create_text_document(file_name="2026-11-11_红杉投后复盘纪要.md", content=..., description=...)]|
|          3. [add_content_to_dataroom(dataroom_id=..., document_ids=[doc_id])]                           |
|          4. [create_share_link(dataroom_id=..., requires_email=True, enable_watermark=True)]            |
|                                                                                                        |
|  Gemini Response: "已归档至数据室【2026 融资尽调】。分享链接已生成：                                        |
|                    🔗 https://app.coneshare.com/d/seq-invest-2026                                      |
|                    该链接已启用访客邮箱门禁及动态防泄密水印。"                                                    |
+--------------------------------------------------------------------------------------------------------+
                                                    │
                                  (几天后访客浏览数据室产生阅读记录)
                                                    ▼
+--------------------------------------------------------------------------------------------------------+
|                                    READING ANALYTICS QUERY                                             |
|                                                                                                        |
|  User: "查看刚才分享给红杉的数据室，有人看了吗？"                                                              |
|                                                                                                        |
|  Gemini: [Calling MCP Tool: list_view_sessions]                                                        |
|                                                                                                        |
|  Gemini Response: "数据室共有 2 位访客完成了阅读：                                                            |
|                    1. alex@sequoia.com 于昨日 16:20 阅读了 18 分钟，Markdown 纪要滚动阅读至 100%，并在 BP    |
|                       PDF 上重点停留了第 5–8 页。                                                        |
|                    2. sarah@sequoia.com 于今晨 09:15 阅读了 5 分钟，完成率 60%。"                            |
+--------------------------------------------------------------------------------------------------------+
```

---

## 2. 🏗️ Architecture & Interaction Diagram

```text
+----------------------------------------------------+
| 1. WEB AI CLIENT CLOUD (Gemini / Claude / ChatGPT) |
|    - User invokes @coneshare or natural prompt     |
|    - Discovers OAuth via 401 + RFC 9728 / RFC 8414 |
|    - Client resolves tool schema & calls MCP Tool  |
+----------------------------------------------------+
                          │
                          │ HTTPS / Streamable HTTP (JSON-RPC)
                          │ Authorization: Bearer <oauth_token | cs_live_...>
                          ▼
+----------------------------------------------------+
| 2. CONESHARE PUBLIC MCP SERVER                     |
|    https://app.coneshare.com/mcp/sse (or /mcp)     |
|                                                    |
|    [FastMCP Application Layer]                     |
|    - Auth Middleware (401 + WWW-Authenticate challenge|
|      for OAuth; forwards Bearer token to backend)  |
|    - Document Primitive:                           |
|      * create_text_document (in-memory UTF-8 PUT)  |
|    - Composable Existing Tools:                    |
|      * list_datarooms / create_dataroom            |
|      * add_content_to_dataroom                     |
|      * create_share_link                           |
|      * list_view_sessions / get_view_session       |
|    - Background Storage Streamer (httpx memory PUT |
|      using CONESHARE_FILESERVER_INTERNAL_URL if set)|
+----------------------------------------------------+
                          │
                          │ Internal REST API calls
                          ▼
+----------------------------------------------------+
| 3. CONESHARE BACKEND (Django REST API & Storage)   |
|    - OAuth 2.1 Server (PKCE S256, DCR, scopes)     |
|    - DRF Auth (APIKeyAuthentication + OAuth2/JWT)  |
|    - Document & Dataroom ORM (`FolderViewSet` get-or-create)|
|    - Cloud File Storage (S3 / Core File Server)    |
|    - Share Link Gateways & Dynamic Watermarking    |
|    - Engagement & ViewSession Tracking Engine      |
+----------------------------------------------------+
```

---

## 3. 🧩 Key Gap Analysis & Implementation Phases

### Phase 1: Composable MCP Tool for Direct LLM Text Document Creation

#### Problem Statement
Currently, document upload in [`mcp-server/coneshare_mcp/tools/documents.py`](../../mcp-server/coneshare_mcp/tools/documents.py) is a multi-step binary flow:
1. `request_document_upload` (returns pre-signed URL)
2. External HTTP PUT binary streaming
3. `finalize_document_upload` (metadata commit)

Web LLMs operate strictly via JSON-RPC parameter passing and cannot perform step 2 directly.

Meanwhile, wrapping everything into a monolithic `save_chat_to_dataroom` tool introduces poor defaults for end users:
- It forces Dataroom creation/attachment even when the user wants a **Personal Document** or folder export.
- It triggers surprise external share links when the user only asked to save notes.
- Its chat-specific naming discourages general use for drafts, reports, SOPs, CSVs, or code artifacts.

#### Solution
Implement a clean, composable document primitive in [`mcp-server/coneshare_mcp/tools/documents.py`](../../mcp-server/coneshare_mcp/tools/documents.py):

```python
@mcp.tool()
async def create_text_document(
    ctx: Context,
    file_name: str = Field(description="Document filename (e.g. '2026-11-11_meeting_minutes.md'; defaults to '.md' if no extension is given)"),
    content: str = Field(description="Full UTF-8 Markdown, CSV, or plain text body of the document"),
    content_type: Optional[str] = Field(default=None, description="Optional MIME type (defaults to 'text/markdown' or inferred from file extension)"),
    path: Optional[str] = Field(default=None, description="Optional root-relative destination folder path in Personal Documents (e.g. 'notes/2026'); missing folders are ensured automatically"),
    description: Optional[str] = Field(default=None, description="Optional summary/description indexed by search_documents"),
) -> dict:
    """Create a text or Markdown document directly in Personal Documents from in-memory content.

    Use '.md' when inline web preview or dynamic watermarking on share links is desired
    (Markdown and CSV preview inline; '.txt' and '.json' are stored as download-only files).
    For local binary files, use request_document_upload + finalize_document_upload instead.
    Compose with add_content_to_dataroom or create_share_link if the user asks to share or attach to a dataroom.
    """
```

#### Internal Execution Pipeline inside MCP Server
1. **Normalize filename & MIME type:**
   - If `file_name` has no extension, append `.md`.
   - Resolve `content_type` (default `"text/markdown"`, or map `.csv` -> `"text/csv"`, `.txt` -> `"text/plain"`, `.json` -> `"application/json"`). Note in docstrings that only `.md`/`.markdown` (`MarkdownRenderer`) and `.csv` (`SpreadsheetRenderer`) support inline preview; `.txt`/`.json` use `GenericFileRenderer` (`download_only`, no watermark preview).
2. **Validate & encode:** Encode `content` into UTF-8 bytes in memory and reject empty/whitespace-only payloads (`len(data) == 0`).
3. **Get-or-create destination folder path (critical):** `POST /api/v1/uploads/document/request/` calls `_get_folder_from_path`, which rejects missing folders with HTTP `400` — and `POST /api/v1/folders/ensure-paths/` renames existing top-level folders (e.g. `Notes` -> `Notes (1)`) for browser batch imports. Instead, when `path` is provided (and after traversal validation via `_normalize_upload_path`), walk `GET /folders/` -> `GET /folders/{id}/` (`FolderViewSet.list` / `retrieve`) along the path segments and call `client.create_folder` only for missing segments so existing folders (like `Notes/2026`) are reused rather than duplicated.
4. **Request upload URL:** Server calls `client.request_document_upload(file_name=file_name, file_size=len(data), path=path)`.
5. **Stream bytes from MCP server (`httpx.AsyncClient`):**
   - Backend `DocumentUploadRequestView` generates `upload_url` using `is_internal=False` (`SITE_DOMAIN`, e.g. `http://localhost:8080/...` in dev or public domain behind firewall in prod).
   - Inside Docker / VPCs where `mcp_server` cannot reach `SITE_DOMAIN`, optionally rewrite the `upload_url` origin to `CONESHARE_FILESERVER_INTERNAL_URL` (when configured in MCP server settings; leave external S3 pre-signed URLs untouched).
   - Execute `PUT` with `content=data` and `headers={"Content-Type": resolved_content_type}`, verifying `response.raise_for_status()`.
6. **Finalize & set description:**
   - Call `client.finalize_document_upload(storage_key=..., unique_name=..., content_type=resolved_content_type, path=path)` (`HTTP 202 Accepted`) to obtain the created document record (`id`).
   - If `description` is provided, call `client.update_document(document_id=doc_id, description=description)` so it is immediately indexed by `search_documents`.
7. **Return created document metadata** (`id`, `name`, `description`, preview/folder info) without hidden dataroom or share-link side effects.

> **Why composition works cleanly:** Existing tools already cover downstream workflows — `list_datarooms(name=...)`, `create_dataroom(...)`, `add_content_to_dataroom(...)`, and `create_share_link(document_id=... | dataroom_id=...)` — keeping Personal Documents as the zero-surprise default.

---

### Phase 2: Authentication for Web AI Apps (OAuth 2.1 + PKCE)

#### Current Constraint
1. Web AI clients (Gemini Custom Apps, Claude.ai Custom Connectors, ChatGPT Remote MCP) do not let end users enter arbitrary `Authorization: Bearer cs_live_...` HTTP headers; they authenticate via **OAuth 2.1 with PKCE (`S256`)** as specified by the MCP Authorization spec.
2. Putting long-lived `cs_live_...` API keys in URL query parameters (`?token=...`) is intentionally **excluded**: it leaks account credentials into reverse-proxy/CDN access logs and client metadata, and query parameters are not reliably preserved across MCP HTTP sessions (`streamable-http` / `sse`). CLI/desktop/test clients continue using `Authorization: Bearer cs_live_...` headers unchanged.

#### Step 2.1: MCP Server Auth Challenge & Protected Resource Discovery
Currently in [`mcp-server/coneshare_mcp/client.py`](../../mcp-server/coneshare_mcp/client.py), missing Bearer headers only raise `ValueError` inside tool execution (`JSON-RPC 200` tool error), so OAuth clients never initiate login.

Update `mcp-server` HTTP transport middleware / FastMCP auth layer:
1. Return **`HTTP 401 Unauthorized`** with header:
   ```http
   WWW-Authenticate: Bearer resource_metadata="https://app.coneshare.com/.well-known/oauth-protected-resource"
   ```
   whenever a request to `/mcp/sse` (or `/mcp`) lacks a Bearer token (preserving MCP client discovery).
2. Expose **RFC 9728 Protected Resource Metadata** at `/.well-known/oauth-protected-resource` pointing `authorization_servers` to `https://app.coneshare.com` and advertising supported scopes (`documents:write`, `datarooms:write`, `analytics:read`).
3. Ensure Nginx reverse proxy config preserves `proxy_buffering off;` and `proxy_read_timeout 86400s;` across Streamable HTTP endpoints (`/mcp/sse`, `/mcp`).

#### Step 2.2: Backend OAuth 2.1 Authorization Server + DRF Integration
Because `ConeshareClient` proxies incoming Bearer tokens directly to the Django REST API, Django must both **issue** and **accept** OAuth 2.1 tokens alongside existing `cs_live_...` API keys:
1. Integrate `django-oauth-toolkit` (DOT) with mandatory PKCE (`S256`).
2. Expose **RFC 8414 Authorization Server Metadata** at `/.well-known/oauth-authorization-server`:
   - Authorization endpoint: `https://app.coneshare.com/oauth/authorize/` (Coneshare consent UI showing requested scopes)
   - Token endpoint: `https://app.coneshare.com/oauth/token/`
   - **Dynamic Client Registration (RFC 7591):** `/oauth/register/` (plus optional pre-configured public clients for Google / Anthropic / OpenAI redirect URIs)
3. **DRF Authentication & Scope Enforcement:**
   - Add DOT `OAuth2Authentication` to `REST_FRAMEWORK['DEFAULT_AUTHENTICATION_CLASSES']` in [`backend/backend/settings.py`](../../backend/backend/settings.py) **after** `APIKeyAuthentication` (so `cs_live_...` keys still bypass JWT/OAuth parsers cleanly).
   - Pair with a permission class alongside `APIKeyTierPermission` in [`backend/core/permissions.py`](../../backend/core/permissions.py) so OAuth-authenticated requests enforce granted scopes (`documents:write`, `datarooms:write`, `analytics:read`) while `APIKey` and interactive `JWT` sessions preserve existing behavior.

---

### Phase 3: Analytics & Reading Tracking Tool Verification

Web AI clients can query reading telemetry using existing MCP tools in [`mcp-server/coneshare_mcp/tools/analytics.py`](../../mcp-server/coneshare_mcp/tools/analytics.py):
- `list_view_sessions`:
  - Filter by `dataroom_id`, `document_id`, `share_link_id`, or `viewer_email`.
  - Returns viewer email, location, total duration, completion rate, `viewed_at`.
- `get_view_session`:
  - Returns full session detail including `page_views` duration breakdown, video metrics, and link clicks.
  - **Format caveat:** Multi-page duration breakdowns (`page_views`) apply to paginated documents (PDF, Office). Markdown documents (`MarkdownRenderer`) set `num_pages = 1`, `has_pages = False`, and track total reading duration + max scroll completion percentage.

Verify tool docstrings in [`mcp-server/coneshare_mcp/tools/analytics.py`](../../mcp-server/coneshare_mcp/tools/analytics.py) give LLMs clear guidance on summarizing both total/scroll engagement (for Markdown) and per-page hotspots (for PDFs/decks).

---

## 4. 📋 Execution Checklist

- [x] **Phase 1: Composable Text Document Creation Tool**
  - [x] Add `ConeshareClient.ensure_folder_path` (walk `GET /folders/` / `GET /folders/{id}/` + `create_folder` so existing folders are reused, avoiding `ensure-paths` auto-renaming) and `create_text_document` helper in `mcp-server/coneshare_mcp/client.py`.
  - [x] Support `CONESHARE_FILESERVER_INTERNAL_URL` rewrite for internal `upload_url` PUTs (leaving external pre-signed S3 URLs untouched).
  - [x] Implement `@mcp.tool() create_text_document` in `mcp-server/coneshare_mcp/tools/documents.py` (default `.md`, UTF-8 size validation, `ensure_folder_path` when `path` is given, `httpx` `PUT`, `finalize_document_upload`, optional `update_document` for `description`).
  - [x] Update tool docstrings & `mcp-server/README.md` (clarifying Personal Documents default, `.md`/`.csv` inline preview vs `.txt`/`.json` `download_only`, and composition with `add_content_to_dataroom` / `create_share_link`).
  - [x] Add unit tests in `mcp-server/tests/` (`.md` default extension, empty-content guard, `ensure_folder_path` reuse/creation order, internal URL rewrite, `description` update, and failed `PUT` handling).

- [x] **Phase 2: OAuth 2.1 (PKCE) & MCP Auth Middleware**
  - [x] Add HTTP `401 Unauthorized` + `WWW-Authenticate` challenge and `/.well-known/oauth-protected-resource` (RFC 9728) to `mcp-server` (`ConeshareRemoteAuthProvider` + `ConeshareTokenVerifier` supporting both OAuth 2.1 tokens and `cs_live_...` API keys).
  - [x] Verify Nginx routing (`coneshare.nginx.conf` for `/.well-known/oauth-authorization-server`, `docs/features/remote-mcp-server.md` for `/.well-known/oauth-protected-resource` + `proxy_buffering off`).
  - [x] Integrate `django-oauth-toolkit` (`3.4.1`) in `backend/` with PKCE (`S256`), RFC 8414 metadata (`/.well-known/oauth-authorization-server`), DCR (`/api/v1/oauth/register/`), and React SPA consent UI (`/oauth/authorize` -> `/api/v1/oauth/consent/`).
  - [x] Wire `OAuth2Authentication` + `OAuth2ScopePermission` into DRF (`backend/backend/settings.py`, `backend/core/permissions.py`) without breaking `APIKeyAuthentication` (`cs_live_...`) or `JWTAuthentication`; add backend, MCP, and frontend tests.

- [ ] **Phase 3: End-to-End Verification with Gemini / Claude / ChatGPT**
  - [ ] Deploy updated MCP server & backend OAuth endpoints to staging/production (`https://app.coneshare.com/mcp/sse`).
  - [ ] Connect from web AI client (Gemini Custom Apps / Claude.ai Custom Connectors) via OAuth consent flow.
  - [ ] Test saving a note into a new Personal Documents subfolder (`create_text_document` with `path="Notes/2026"`).
  - [ ] Test saving a Markdown doc + attaching to Dataroom + creating a watermarked/email-gated share link; verify rendering and watermark overlay in viewer.
  - [ ] Test natural-language analytics query (`list_view_sessions`, `get_view_session`) across Markdown and PDF dataroom items.
