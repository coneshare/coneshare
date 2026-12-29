# Global Cross-Workspace Search & External Visitor Search Plan

> **Status:** Planned (Todo)  
> **Builds On:** PR #465 (`feat(documents): support document search by filename and description in Web UI and MCP (#388)`)  
> **Goal:** Close the remaining two search UX gaps—(1) cross-folder search for external Dataroom visitors and (2) cross-workspace/cross-dataroom global search via `⌘K` Command Palette—without introducing duplicate in-page search boxes or reworking existing page-level search components, while keeping a clean extension path for Enterprise full-text search.

---

## 1. Current Baseline & Identified Gaps

After PR #465, authenticated users have three container-scoped search entry points:

| Surface | Endpoint | Scope |
| :--- | :--- | :--- |
| `DocumentsPage` | `GET /api/v1/documents/?search=` + `GET /api/v1/folders/search/?search=` | Personal library files & folders (`created_by=user`, excludes `FOLDER_TYPE_VAULT`) |
| `DataroomsPage` | `GET /api/v1/datarooms/?search=` | Dataroom list filtered by Dataroom name |
| `DataroomPage` | `GET /api/v1/datarooms/{id}/search/?q=` | Folders & documents across folders inside **one** Dataroom (with `location`) |
| `DataroomViewer` *(Visitor)* | *None (client-side `useMemo` filter)* | Filters `scopeData.items` inside the **currently open directory only** |

### Gaps to Address
1. **External Visitor Cross-Folder Search Missing:** Visitors opening multi-level VDR share links cannot search files nested inside subfolders (`DataroomViewer` only filters the currently visible level by `name` and `document_type`).
2. **No Cross-Dataroom / Global Search:** Direct-upload (`Vault`) files or files inside shared Datarooms do not appear in `/documents/?search=`, and `/datarooms/?search=` only matches Dataroom names. Users who forget which Dataroom contains a file have to open rooms one by one.
3. **Enterprise Full-Text Upgrade Path:** Once Go-backed full-text search (`core-serv`, gated by `.lic` `fulltext_search`) is introduced, both in-page search and global/visitor search should adopt it incrementally without rewriting UI search inputs.

---

## 2. UX & Layout Design Principle: Avoiding Duplicate Search Boxes

Putting a full-width top-bar text `<input>` right above `DocumentsPage` / `DataroomPage` (which already have a toolbar `SearchBox` on the right) would look redundant and confuse users about which box to use.

Instead, separate the two mental models cleanly (matching Notion / Linear / Papermark):

```text
+-------------------------------------------------------------------------+
| Sidebar                        | Header (Breadcrumbs)                    |
|  [🔍 Quick Search       ⌘K]    |                                         |
|  - Documents                   |  Toolbar: [★ Starred]    [SearchBox]    |
|  - Datarooms                   |  (In-place filter/search for THIS view) |
|  - Links                       |                                         |
+-------------------------------------------------------------------------+
```

1. **Global Search = `⌘K` Trigger Button + Centered Command Palette Modal**
   - Placed in the Sidebar header/nav (or right side of [Header.jsx](file:///Users/xiez/coneshare/frontend/src/components/layout/Header.jsx)) as a compact trigger button (`Quick search... ⌘K`), **not** a second toolbar text field.
   - Responsible for cross-workspace discovery and instant navigation across My Documents, Datarooms, and files inside any accessible Dataroom.
2. **In-Page `SearchBox` = Container-Scoped Search / Filter (Unchanged)**
   - Stays in [DocumentsPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/DocumentsPage.jsx), [DataroomsPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/DataroomsPage.jsx), and [DataroomPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/DataroomPage.jsx).
   - Preserves in-place table interactions (Starred filter, multi-select move/delete, subfolder upload context) and avoids breaking single-room isolation when reviewing a specific deal.

---

## 3. Phase 1: External Visitor Cross-Folder Dataroom Search (VDR Priority)

### Backend (`backend/sharelinks/`)
- Add public search endpoint for dataroom share links, e.g.:
  `GET /api/v1/links/view/{slug}/search/?q=...` (trimmed, capped at 200 chars, empty query returns `{'items': []}`).
- **Access & Gateway Enforcement:** Reuse the same link access verification used by dataroom viewer endpoints (active/non-expired link, password session validation, email/allowlist verification).
- **Strict Depth Visibility Filtering (Critical Security Rule):**
  - Collect `ShareLinkDataroomSetting` visibility rules for the link.
  - Traverse from root down only through folders whose effective `is_visible` is `True` (a visible child inside a hidden ancestor folder must **never** be reachable or returned).
  - Return only matching `DataroomFolder` and `DataroomDocument` items (`document__deleted_at__isnull=True`) whose `is_visible` is `True` and whose entire ancestor path is visible.
  - Ensure `location` strings only include visible ancestor folder names and never leak hidden parent folder names, internal creator PII, or Vault storage paths.
  - Match on `DataroomFolder.name`, `DataroomDocument.name`, `Document.name`, and (if appropriate for visitors) `Document.description`.

### Frontend (`frontend/src/components/viewer/DataroomViewer.jsx`)
- **Reuse existing input & `⌘K` shortcut** (`DataroomViewer.jsx:423-495`)—zero new search box UI needed.
- Switch from synchronous `allItems.filter()` to debounced (300ms) server search with `fetchSeqRef` stale-response guard when query is non-empty:
  - Display `location` breadcrumb beneath each hit so visitors know where the file lives.
  - Clicking a hit opens that document directly in the viewer (with proper breadcrumb context) or navigates into the matched folder and clears the search query.
  - Keep existing directory listing instant when the search box is cleared.

---

## 4. Phase 2: Cross-Workspace Global Search (`⌘K` Command Palette)

### Backend (`GET /api/v1/search/`)
- Add an authenticated global search endpoint under `core/` (or dedicated `search/` app):
  - Query params: `q` (trimmed, `[:200]`), optional `types` filter (`documents,folders,datarooms,dataroom_items`), optional `limit` (capped, e.g., max 20 per section).
  - **Strict Permission Scoping:**
    1. **Personal Library:** `Document.objects.active().filter(organization=org, created_by=user).exclude(folder__folder_type=Folder.FOLDER_TYPE_VAULT)` and personal `Folder` items owned by `user`.
    2. **Datarooms:** `get_dataroom_queryset_for_user(user)` matching `Dataroom.name`.
    3. **Inside Datarooms:** `DataroomDocument` (`document__deleted_at__isnull=True`) and `DataroomFolder` scoped to `dataroom__in=get_dataroom_queryset_for_user(user)`. Each hit includes `{ id, type, name, dataroom_id, dataroom_name, document_id, folder_id, location }` so direct-upload Vault files and shared-room files are both discoverable.
  - Keep N+1-free serialization using in-memory `folder_parent_map` / `_dataroom_folder_map` helpers.

### Frontend (`CommandPalette`)
- Add compact `Quick Search (⌘K)` trigger in Sidebar (`SidebarContent` / `SidebarFooter`) or `Header.jsx` right area.
- Global `⌘K` / `Ctrl+K` listener opens a Radix/shadcn `Dialog`-based Command Palette:
  - 300ms debounced `searchWorkspace(q)` call with sequence guard.
  - Grouped results: **Documents**, **Datarooms**, **Files in Datarooms** (with source pill showing `[Dataroom Name] · Folder / Subfolder`).
  - Full keyboard navigation (`ArrowUp`, `ArrowDown`, `Enter`, `Escape`).
  - Navigating to a result jumps directly to `/documents/{id}`, `/documents/folders/{id}`, `/datarooms/{id}`, or `/documents/{docId}?from_dataroom={roomId}&from_folder={folderId}`.
- **Note on Shortcut Priority:** `DataroomViewer` renders on public share routes outside the authenticated app shell, so its local `⌘K` shortcut will not conflict with the authenticated app shell's global `⌘K`.

### MCP Server (`mcp-server/`)
- Optionally add a `search_workspace` tool (or `search_dataroom_content`) so AI agents can locate files across both personal library and shared/direct-upload Datarooms in one tool call.

---

## 5. Phase 3: Enterprise Full-Text Content Search Hook-In (`coneshare-ee`)

When Enterprise full-text search (Go `core-serv` inverted index + Ed25519 `.lic` gate) is enabled:

1. **Same Search Entry Points:**
   - Existing `DocumentsPage` (`/documents/?search=`), `DataroomPage` (`/datarooms/{id}/search/`), Phase 1 Visitor Search, and Phase 2 `⌘K` Command Palette all reuse the exact same trigger & debounce mechanics.
2. **Incremental UI Enhancements (gated by `PublicSettingsView` `features`):**
   - When results contain `{ matched_page, snippet }` from the Go search engine, render a single-line escaped/highlighted excerpt + `Page X` badge underneath `item.location` (e.g., in [DraggableItem.jsx](file:///Users/xiez/coneshare/frontend/src/components/documents/DraggableItem.jsx#L147-L151) and Command Palette items).
   - Pass `?page={matched_page}` on navigation so document/dataroom viewers open directly on the matching page.
3. **Watermark / Copy-Protection Parity:**
   - If a share link strips text layer content (`enable_watermark` / copy restriction), visitor full-text snippets must be suppressed/redacted in `core-serv` so full-text search cannot leak protected document text.

---

## 6. Verification Checklist (When Implementing Each Phase)

- **Phase 1 (Visitor Search):**
  - Hidden folder + visible child inside hidden folder never returned in `/links/view/{slug}/search/`.
  - `location` never contains names of hidden ancestors.
  - Password/allowlist/expired link gates return 401/403/404 consistently with `DataroomViewer`.
  - Frontend Vitest: debounced search, stale-response discard, folder navigation clearing search.
- **Phase 2 (`⌘K` Global Search):**
  - Cross-org isolation + non-collaborator Dataroom isolation tests.
  - Direct-upload (`Vault`) document inside a Dataroom is searchable and displays target `dataroom_name` + `location`.
  - No duplicate stacked `<input>` bars on `DocumentsPage` or `DataroomPage`.
