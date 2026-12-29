# Dataroom v1 Storage Retirement & Flat v2 Vault Storage Plan

> **Status:** Planned / Post-2.0.0  
> **Target:** `v2.0.1` (Phase 1) / `v2.1.0+` (Phase 2)  
> **Related Issue:** Sentry `PYTHON-DJANGO-P3`  
> **Related Docs:** `backend/docs/dataroom-vault-storage-refactor.md`

---

## 1. Context & Problem Statement

### Triggering Incident (`PYTHON-DJANGO-P3`)
During `PATCH /api/v1/dataroom-folders/{pk}/`, renaming a visual `DataroomFolder` to a name that had previously been used by another direct-uploaded folder in the same dataroom raised an unhandled HTTP 500:

```text
IntegrityError: duplicate key value violates unique constraint "unique_active_vault_folder_name"
```

For `v2.0.0`, we shipped a minimal, zero-risk hotfix in `backend/datarooms/services.py` (`sync_dataroom_folder_rename()`):
- Query only active folders (`Folder.objects.active()`) with `folder_type=Folder.FOLDER_TYPE_VAULT` for v2 datarooms.
- Deduplicate the backing folder name via `get_unique_name()` scoped to the active constraint (`(organization, parent, folder_type='vault')` for v2, `(created_by, parent)` for v1).
- Guard `curr_folder.save(update_fields=['name'])` with a savepoint (`with transaction.atomic():`) and `except IntegrityError` logging a warning.

While safe for `v2.0.0`, this incident highlighted deeper structural complexity that should be cleaned up in subsequent releases.

### Why Backing Vault Folders Drift From Visual `DataroomFolder`s
1. **`DELETE` / `MOVE` intentionally do not sync backing vault folders:**
   - `Document.folder` uses `on_delete=models.CASCADE`. A direct-uploaded `Document` inside a vault subfolder can still be linked/referenced by another dataroom. Deleting the backing vault `Folder` inside `remove_dataroom_content()` would risk cascading deletion of surviving shared documents. (Safe relocation + vault folder deletion is therefore deferred to full dataroom deletion in `delete_dataroom()`.)
   - Moving a `DataroomFolder` to another parent (e.g., an empty manually created folder or a library-linked folder) has no guaranteed corresponding parent `Folder` in the vault.
2. **Why `sync_dataroom_folder_rename()` is disproportionately complex vs `sync_dataroom_document_rename()`:**
   - `DataroomDocument` has a direct `document` FK ($O(1)$ lookup) and a single uniqueness scope `(created_by, folder, name)`.
   - `DataroomFolder` has **no FK** to any physical vault `Folder`. `sync_dataroom_folder_rename()` has to walk `dfolder.parent` upward, branch across v2 (`dataroom.vault_folder` / `__datarooms__/<id>`) and v1 (`Dataroom Uploads/<Name>`), and walk downward with $O(\text{depth})$ queries, then handle two different DB unique constraints.
3. **v2 vault subfolders have zero runtime consumers:**
   - All dataroom UI rendering, sharing, ZIP folder downloads, search, permissions, and storage quota calculations rely strictly on `DataroomFolder`, `DataroomDocument`, and `Document.storage_key`.
   - Nothing reads a v2 vault subfolder's `Folder.name` or hierarchy. Mirroring visual folder trees inside the hidden `__datarooms__/<id>/` vault is pure legacy carryover from v1 (`Dataroom Uploads`, which was visible in the user's personal Documents library).

---

## 2. Phase 1 — Flatten v2 Vault Storage (`v2.0.1` / `v2.1.0`)

**Goal:** Eliminate mirrored subfolder trees and folder rename syncing for v2 datarooms without requiring a database migration.

### Changes
1. **`backend/datarooms/services.py` — `get_or_create_dataroom_storage_folder()`**
   - For `dataroom.storage_version >= 2`, allocate/return `dataroom.vault_folder` directly without creating nested `relative_path` subfolders under `dataroom.vault_folder`.
   - Direct-uploaded `Document` records attach directly to `dataroom.vault_folder`; filename collisions are already handled by `_get_unique_document_name()` during document creation and `sync_dataroom_document_rename()`.
2. **`backend/datarooms/services.py` — `sync_dataroom_folder_rename()`**
   - Short-circuit immediately for v2 datarooms:
     ```python
     if dataroom.storage_version >= 2:
         return
     ```
   - Retain v1 renaming sync only until Phase 2 retires v1 completely.
3. **Backward Compatibility for Existing v2 Vault Subfolders**
   - Keep `delete_dataroom()` traversing `storage_folder.get_descendants()` so any historical nested vault subfolders created prior to Phase 1 continue to be relocated/cleaned up cleanly with no data migration required.
4. **Tests to Update**
   - `backend/tests/datarooms/test_views.py`: update `test_rename_direct_uploaded_folder_propagates` (and the collision test) to reflect flat v2 vault storage (documents stored directly under `dataroom.vault_folder`, no vault subfolder created or renamed).
   - `backend/tests/documents/test_vault_storage_refactor.py`: update `test_dataroom_storage_folder_lifecycle_and_link` where `relative_path="sub1/sub2/file.pdf"` currently asserts nested vault subfolders.

---

## 3. Phase 2 — Retire Legacy v1 (`Dataroom Uploads`) Compatibility (`v2.1.0+` / `v2.2.0`)

**Goal:** Migrate all remaining `storage_version < 2` datarooms to v2 System Vault and remove all v1 storage compatibility code across backend and frontend.

### Step 2.1 — Automated Migration of Remaining v1 Datarooms
- Ship a release migration / management command (reusing the existing `upgrade_dataroom_to_v2()` service) that:
  1. Iterates over all `Dataroom.objects.filter(storage_version__lt=2)` records and upgrades each to v2 (`vault_folder` linked, legacy subfolders/documents moved into `__datarooms__/<dataroom_id>/`, `created_by=None`, `folder_type='vault'`).
  2. Recalculates affected users' personal storage usage (`recalculate_user_document_size`).
  3. Verifies zero remaining v1 datarooms via `python manage.py check_vault_integrity`.
- Call out the one-way v1 → v2 storage upgrade clearly in the release notes.

### Step 2.2 — Backend Cleanup
Once all instances have migrated (either in the same minor release after the data migration or the following release):
- **`backend/datarooms/services.py`**:
  - Remove v1 `Dataroom Uploads` branches from `get_or_create_dataroom_storage_folder()`, `delete_dataroom()`, `remove_dataroom_content()`, and `is_direct_upload_dataroom_document()`.
  - Remove `sync_dataroom_rename()` (already v1-only), `sync_dataroom_folder_rename()`, and `upgrade_dataroom_to_v2()`.
- **`backend/datarooms/views.py`**:
  - Remove the `dataroom.storage_version < 2` personal-quota branch in `upload_request()` and `upload_finalize()`.
  - Remove the `sync_dataroom_folder_rename()` call from `DataroomFolderViewSet.perform_update()`.
- **`backend/datarooms/admin_views.py` & `backend/datarooms/serializers.py`**:
  - Remove manual v1 → v2 upgrade admin endpoint, `storage_version < 2` filters, and serializer fields/actions dedicated to v1 upgrades.
- **`backend/core/management/commands/check_vault_integrity.py` & `backend/datarooms/models.py`**:
  - Update integrity checks to assert all datarooms use v2 vault storage.
  - Deprecate and drop `Dataroom.storage_version` in a subsequent schema migration once no code or API consumer depends on it.

### Step 2.3 — Frontend Cleanup
- Remove v1 storage upgrade UI controls, legacy storage badges, and the `upgradeDataroomStorage` API helper in `frontend/src/services/api.js` and `frontend/src/pages/DataroomPage.jsx` / admin pages.

---

## 4. Safeguards & Verification Checklist

### Safeguards
- Do **not** remove v1 fallback branches in Phase 2 until a verified data migration guarantees `Dataroom.objects.filter(storage_version__lt=2).count() == 0`.
- Keep `delete_dataroom()` descendant cleanup even after Phase 1 & Phase 2 so older v2 vault trees are always safely emptied and deleted without cascading onto shared documents.
- Preserve `check_vault_integrity` coverage for `Folder.folder_type`, `Dataroom.vault_folder`, and orphan vault detection.

### Verification
- `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest -q tests/datarooms/test_views.py`
- `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest -q tests/documents/test_vault_storage_refactor.py`
- `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest -q tests/core/test_check_vault_integrity.py`
- `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest -q tests/core/test_admin_views.py`
- `cd frontend && npx vitest run src/tests/pages/DataroomPage.test.jsx` (for Phase 2 frontend cleanup)
