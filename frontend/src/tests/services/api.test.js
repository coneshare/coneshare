import { vi, describe, it, expect, beforeEach, afterEach } from "vitest";
import api from "../../services/api";
import {
  createOwnerQnaMessage,
  createOwnerQnaThread,
  createPublicQnaMessage,
  createPublicQnaThread,
  getDocumentPreviewData,
  getDocumentStatus,
  getOwnerQnaThreads,
  getPublicQnaMessages,
  getPublicQnaSummary,
  getPublicQnaThreads,
  getShareLinkViewData,
  getDatarooms,
  addContentToDataroom,
  syncFolderToDatarooms,
  updateOwnerQnaThreadStatus,
  downloadDataroomFolder,
  downloadDataroomArchive,
} from "../../services/api";
import { topProgress } from "../../lib/topProgress";
import i18n from "../../i18n";
import { getLocalizedErrorMessage } from "../../utils/errorTranslator";
import { DATAROOM_VIEWER_PAGE_SIZE } from "../../constants/pagination";
import axios from "axios";
import { toast } from "sonner";

vi.mock("sonner", () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
  },
}));

// Mock axios. The factory ensures that when api.js calls axios.create(), it gets
// a real axios instance, while the top-level axios.post used for token
// refresh remains a separate mock function.
vi.mock("axios", async (importOriginal) => {
  const actualAxios = await importOriginal();
  const mockCreatedInstance = actualAxios.default.create();

  return {
    default: {
      create: () => mockCreatedInstance,
      post: vi.fn(),
    },
  };
});

describe("API Service Interceptors", () => {
  let mockAdapter;
  let originalWindowLocation;

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();

    // Spy on localStorage to track calls
    vi.spyOn(Storage.prototype, "removeItem");

    // Mock the adapter for the 'api' instance to control its responses
    mockAdapter = vi.fn();
    api.defaults.adapter = mockAdapter;

    // Mock window.location for redirection tests
    originalWindowLocation = window.location;
    delete window.location;
    window.location = {
      href: "",
    };
  });

  afterEach(() => {
    window.location = originalWindowLocation;
  });

  describe("Request Interceptor", () => {
    it("should add Authorization header if access token exists", async () => {
      localStorage.setItem("access_token", "test_token");
      mockAdapter.mockResolvedValue({ data: "success" });

      await api.get("/test");

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.headers.Authorization).toBe("Bearer test_token");
    });

    it("should not add Authorization header if no access token exists", async () => {
      mockAdapter.mockResolvedValue({ data: "success" });

      await api.get("/test");

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.headers.Authorization).toBeUndefined();
    });
  });

  describe("Response Interceptor", () => {
    it("should refresh token and retry original request on 401", async () => {
      localStorage.setItem("refresh_token", "test_refresh_token");

      // Mock the first API call to fail with 401
      mockAdapter.mockRejectedValueOnce({
        response: { status: 401 },
        config: { url: "/protected", headers: {} },
      });

      // Mock the successful retry
      mockAdapter.mockResolvedValueOnce({ data: "success" });

      // Mock the refresh token call to succeed
      axios.post.mockResolvedValue({
        data: { access: "new_access_token" },
      });

      const response = await api.get("/protected");

      // Verify refresh endpoint was called
      expect(axios.post).toHaveBeenCalledTimes(1);
      expect(axios.post).toHaveBeenCalledWith("/api/v1/token/refresh/", {
        refresh: "test_refresh_token",
      });

      // Verify new token was stored
      expect(localStorage.getItem("access_token")).toBe("new_access_token");

      // Verify original request was retried with new token
      expect(mockAdapter).toHaveBeenCalledTimes(2);
      const retryConfig = mockAdapter.mock.calls[1][0];
      expect(retryConfig.headers.Authorization).toBe(
        "Bearer new_access_token"
      );

      // Verify final response is correct
      expect(response.data).toBe("success");
    });

    it("should redirect to login if refresh token call fails", async () => {
      localStorage.setItem("refresh_token", "test_refresh_token");
      const refreshError = new Error("Refresh failed");
      axios.post.mockRejectedValue(refreshError);

      mockAdapter.mockRejectedValue({
        response: { status: 401 },
        config: { url: "/protected" },
      });

      await expect(api.get("/protected")).rejects.toThrow(refreshError);

      expect(localStorage.removeItem).toHaveBeenCalledWith("access_token");
      expect(localStorage.removeItem).toHaveBeenCalledWith("refresh_token");
      expect(window.location.href).toBe("/login");
    });

    it("should redirect to login on 401 if no refresh token exists", async () => {
      const originalError = {
        response: { status: 401 },
        config: { url: "/protected" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/protected")).rejects.toBe(originalError);

      expect(axios.post).not.toHaveBeenCalled();
      expect(window.location.href).toBe("/login");
      expect(localStorage.removeItem).toHaveBeenCalled();
    });

    it("should handle multiple concurrent requests with a single token refresh", async () => {
      localStorage.setItem("refresh_token", "test_refresh_token");

      // Mock initial failed requests.
      const error401_1 = {
        response: { status: 401 },
        config: { headers: {}, url: '/protected1' },
      };
      const error401_2 = {
        response: { status: 401 },
        config: { headers: {}, url: '/protected2' },
      };
      mockAdapter.mockRejectedValueOnce(error401_1); // for /protected1
      mockAdapter.mockRejectedValueOnce(error401_2); // for /protected2

      // Mock successful retries.
      mockAdapter.mockResolvedValue({ data: "success" });

      // Mock successful token refresh.
      axios.post.mockResolvedValue({
        data: { access: "new_access_token" },
      });

      // Fire two requests concurrently.
      const promise1 = api.get("/protected1");
      const promise2 = api.get("/protected2");

      const [response1, response2] = await Promise.all([promise1, promise2]);

      // Verify that refresh was only called once for both requests.
      expect(axios.post).toHaveBeenCalledTimes(1);
      expect(axios.post).toHaveBeenCalledWith("/api/v1/token/refresh/", {
        refresh: "test_refresh_token",
      });

      // Verify both requests eventually succeeded.
      expect(response1.data).toBe("success");
      expect(response2.data).toBe("success");

      // Verify new token was stored.
      expect(localStorage.getItem("access_token")).toBe("new_access_token");
    });

    it("should not redirect to login for wrong share-link password (public flow 401)", async () => {
      const originalError = {
        response: {
          status: 401,
          data: { message: "Invalid password.", protectionType: "password" },
        },
        config: { url: "/links/test-slug/verify-password/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.post("/links/test-slug/verify-password/", { password: "wrong" })).rejects.toBe(originalError);

      expect(axios.post).not.toHaveBeenCalled();
      expect(window.location.href).toBe("");
    });

    it("should not refresh or redirect for any 401 carrying public protectionType", async () => {
      const originalError = {
        response: {
          status: 401,
          data: { message: "Password required", protectionType: "password" },
        },
        config: { url: "/links/test-slug/any-public-endpoint/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/links/test-slug/any-public-endpoint/")).rejects.toBe(originalError);

      expect(axios.post).not.toHaveBeenCalled();
      expect(window.location.href).toBe("");
    });

    it.each(["password", "email", "nda"])(
      "should suppress error toast on /view-data/ when 401 protectionType is %s",
      async (protectionType) => {
        const originalError = {
          response: {
            status: 401,
            data: { message: `${protectionType} required`, protectionType },
          },
          config: { url: "/links/test-slug/view-data/" },
        };
        mockAdapter.mockRejectedValue(originalError);

        await expect(api.get("/links/test-slug/view-data/")).rejects.toBe(originalError);

        expect(toast.error).not.toHaveBeenCalled();
        expect(axios.post).not.toHaveBeenCalled();
        expect(window.location.href).toBe("");
      }
    );

    it("should display error toast for 401 on non-view-data endpoints (e.g. invalid password)", async () => {
      const originalError = {
        response: {
          status: 401,
          data: { message: "Invalid password.", protectionType: "password" },
        },
        config: { url: "/links/test-slug/verify-password/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.post("/links/test-slug/verify-password/", { password: "wrong" })).rejects.toBe(originalError);

      expect(toast.error).toHaveBeenCalledWith("Invalid password.");
    });

    it("should parse blob response error containing JSON protectionType and prevent redirect to /login", async () => {
      const errorJson = JSON.stringify({ detail: "Password required", protectionType: "password" });
      const blob = new Blob([errorJson], { type: "application/json" });

      const originalError = {
        response: {
          status: 401,
          data: blob,
        },
        config: { url: "/links/test-slug/download-folder/f1/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      let caught;
      try {
        await api.get("/links/test-slug/download-folder/f1/", { responseType: "blob" });
      } catch (err) {
        caught = err;
      }

      expect(window.location.href).toBe("");
      expect(caught.response.data.protectionType).toBe("password");
      expect(axios.post).not.toHaveBeenCalled();
    });

    it("should parse blob response error detail on 403 and display translated error toast", async () => {
      const errorJson = JSON.stringify({ detail: "You do not have permission to view this document." });
      const blob = new Blob([errorJson], { type: "application/json" });

      const originalError = {
        response: {
          status: 403,
          data: blob,
        },
        config: { url: "/links/test-slug/download-folder/f1/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/links/test-slug/download-folder/f1/", { responseType: "blob" })).rejects.toBe(originalError);

      expect(originalError.response.data.detail).toBe("You do not have permission to view this document.");
      expect(toast.error).toHaveBeenCalled();
    });

    it("should not redirect to /login on 401 when request is for public viewer route without refresh token and should display toast", async () => {
      window.location.pathname = "/view/public-slug";

      const originalError = {
        response: {
          status: 401,
          data: { detail: "Unauthorized" },
        },
        config: { url: "/links/public-slug/data/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/links/public-slug/data/")).rejects.toBe(originalError);

      expect(window.location.href).toBe("");
      expect(toast.error).toHaveBeenCalled();
    });

    it("should not redirect to /login when token refresh fails for public viewer on /view/:slug route", async () => {
      window.location.pathname = "/view/public-slug";
      localStorage.setItem("refresh_token", "stale_token");
      axios.post.mockRejectedValue(new Error("Refresh failed"));

      const originalError = {
        response: {
          status: 401,
          data: { detail: "Unauthorized link" },
        },
        config: { url: "/links/public-slug/data/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/links/public-slug/data/")).rejects.toBeDefined();

      expect(window.location.href).toBe("");
      expect(localStorage.removeItem).toHaveBeenCalledWith("access_token");
      expect(localStorage.removeItem).toHaveBeenCalledWith("refresh_token");
      expect(toast.error).toHaveBeenCalled();
    });

    it("should not redirect to /login when token refresh fails on public upload route /upload/:slug", async () => {
      window.location.pathname = "/upload/request-slug";
      localStorage.setItem("refresh_token", "stale_token");
      axios.post.mockRejectedValue(new Error("Refresh failed"));

      const originalError = {
        response: {
          status: 401,
          data: { detail: "File request expired" },
        },
        config: { url: "/file-requests/request-slug/public/" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/file-requests/request-slug/public/")).rejects.toBeDefined();

      expect(window.location.href).toBe("");
      expect(toast.error).toHaveBeenCalled();
    });

    it("should redirect to /login on 401 when fetching protected document view-sessions without refresh token", async () => {
      const originalError = {
        response: {
          status: 401,
          data: { detail: "Authentication credentials were not provided." },
        },
        config: { url: "/documents/doc-1/view-sessions/?page=1" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/documents/doc-1/view-sessions/?page=1")).rejects.toBe(originalError);

      expect(window.location.href).toBe("/login");
    });

    it("should redirect to /login on 401 when fetching protected analytics links without refresh token", async () => {
      const originalError = {
        response: {
          status: 401,
          data: { detail: "Authentication credentials were not provided." },
        },
        config: { url: "/analytics/links/?page=1" },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(api.get("/analytics/links/?page=1")).rejects.toBe(originalError);

      expect(window.location.href).toBe("/login");
    });
  });

  describe("Share Link View Data Params", () => {
    it("should include limit and offset when provided", async () => {
      mockAdapter.mockResolvedValue({ data: { ok: true } });

      await getShareLinkViewData("slug-1", {
        parentId: "folder-1",
        limit: DATAROOM_VIEWER_PAGE_SIZE,
        offset: DATAROOM_VIEWER_PAGE_SIZE * 2,
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-1/view-data/");
      expect(requestConfig.params).toEqual({
        parent_id: "folder-1",
        limit: DATAROOM_VIEWER_PAGE_SIZE,
        offset: DATAROOM_VIEWER_PAGE_SIZE * 2,
      });
    });

    it("should omit limit and offset when not provided", async () => {
      mockAdapter.mockResolvedValue({ data: { ok: true } });

      await getShareLinkViewData("slug-2", {
        parentId: "folder-2",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-2/view-data/");
      expect(requestConfig.params).toEqual({
        parent_id: "folder-2",
      });
    });

    it("should include viewSessionId parameter when provided", async () => {
      mockAdapter.mockResolvedValue({ data: { ok: true } });

      await getShareLinkViewData("slug-3", {
        dataroomDocumentId: "doc-1",
        viewSessionId: "session-123",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-3/view-data/");
      expect(requestConfig.params).toEqual({
        dataroom_document_id: "doc-1",
        view_session_id: "session-123",
      });
    });
  });

  describe("Share Link Q&A Params", () => {
    it("should include context when fetching public Q&A threads", async () => {
      mockAdapter.mockResolvedValue({ data: [] });

      await getPublicQnaThreads("slug-1", {
        viewSessionId: "view-1",
        dataroomDocumentId: "ddoc-1",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-1/qna-threads/");
      expect(requestConfig.params).toEqual({
        view_session_id: "view-1",
        dataroom_document_id: "ddoc-1",
      });
    });

    it("should include context when fetching public Q&A summary", async () => {
      mockAdapter.mockResolvedValue({ data: { thread_count: 2 } });

      await getPublicQnaSummary("slug-1", {
        viewSessionId: "view-1",
        dataroomFolderId: "folder-1",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-1/qna-summary/");
      expect(requestConfig.params).toEqual({
        view_session_id: "view-1",
        dataroom_folder_id: "folder-1",
      });
    });

    it("should send context when creating public Q&A threads", async () => {
      mockAdapter.mockResolvedValue({ data: { id: "thread-1" } });

      await createPublicQnaThread("slug-1", {
        viewSessionId: "view-1",
        subject: "Subject",
        body: "Body",
        dataroomFolderId: "folder-1",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-1/qna-threads/");
      expect(JSON.parse(requestConfig.data)).toEqual({
        view_session_id: "view-1",
        subject: "Subject",
        body: "Body",
        dataroom_folder_id: "folder-1",
      });
    });

    it("should include view session when fetching public Q&A messages", async () => {
      mockAdapter.mockResolvedValue({ data: [] });

      await getPublicQnaMessages("slug-1", "thread-1", { viewSessionId: "view-1" });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-1/qna-threads/thread-1/messages/");
      expect(requestConfig.params).toEqual({ view_session_id: "view-1" });
    });

    it("should post public Q&A replies", async () => {
      mockAdapter.mockResolvedValue({ data: { id: "msg-1" } });

      await createPublicQnaMessage("slug-1", "thread-1", {
        viewSessionId: "view-1",
        body: "Reply",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/links/slug-1/qna-threads/thread-1/messages/");
      expect(JSON.parse(requestConfig.data)).toEqual({
        view_session_id: "view-1",
        body: "Reply",
      });
    });
  });

  describe("Owner Q&A Params", () => {
    it("should fetch owner Q&A threads with document and status filters", async () => {
      mockAdapter.mockResolvedValue({ data: [] });

      await getOwnerQnaThreads({ documentId: "doc-1", status: "open" });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/qna-threads/");
      expect(requestConfig.params).toEqual({
        document_id: "doc-1",
        status: "open",
      });
    });

    it("should patch owner Q&A thread status", async () => {
      mockAdapter.mockResolvedValue({ data: { id: "thread-1", status: "closed" } });

      await updateOwnerQnaThreadStatus("thread-1", "closed");

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/qna-threads/thread-1/");
      expect(JSON.parse(requestConfig.data)).toEqual({ status: "closed" });
    });

    it("should post owner Q&A replies", async () => {
      mockAdapter.mockResolvedValue({ data: { id: "msg-1" } });

      await createOwnerQnaMessage("thread-1", "Owner reply");

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/qna-threads/thread-1/messages/");
      expect(JSON.parse(requestConfig.data)).toEqual({ body: "Owner reply" });
    });

    it("should post owner-created Q&A threads", async () => {
      mockAdapter.mockResolvedValue({ data: { id: "thread-1" } });

      await createOwnerQnaThread({
        shareLinkId: "link-1",
        subject: "Owner question",
        body: "Please review this.",
      });

      const requestConfig = mockAdapter.mock.calls[0][0];
      expect(requestConfig.url).toBe("/qna-threads/");
      expect(JSON.parse(requestConfig.data)).toEqual({
        share_link_id: "link-1",
        subject: "Owner question",
        body: "Please review this.",
      });
    });
  });

  describe("Dataroom Archive and Folder Downloads", () => {
    it("should trigger native anchor download for dataroom archive with viewSessionId", () => {
      const appendChildSpy = vi.spyOn(document.body, "appendChild");
      const clickSpy = vi.fn();

      const originalCreateElement = document.createElement.bind(document);
      vi.spyOn(document, "createElement").mockImplementation((tag) => {
        const el = originalCreateElement(tag);
        if (tag === "a") {
          el.click = clickSpy;
        }
        return el;
      });

      downloadDataroomArchive("my-slug", "view-123");

      expect(clickSpy).toHaveBeenCalled();
      const createdAnchor = appendChildSpy.mock.calls.find((call) => call[0].tagName === "A")?.[0];
      expect(createdAnchor).toBeDefined();
      expect(createdAnchor.href).toContain("/api/v1/links/my-slug/download-dataroom/?view_session_id=view-123");
      expect(createdAnchor.getAttribute("download")).toBe("");

      vi.restoreAllMocks();
    });

    it("should trigger native anchor download for dataroom folder with viewSessionId", () => {
      const appendChildSpy = vi.spyOn(document.body, "appendChild");
      const clickSpy = vi.fn();

      const originalCreateElement = document.createElement.bind(document);
      vi.spyOn(document, "createElement").mockImplementation((tag) => {
        const el = originalCreateElement(tag);
        if (tag === "a") {
          el.click = clickSpy;
        }
        return el;
      });

      downloadDataroomFolder("my-slug", "folder-456", "view-123");

      expect(clickSpy).toHaveBeenCalled();
      const createdAnchor = appendChildSpy.mock.calls.find((call) => call[0].tagName === "A")?.[0];
      expect(createdAnchor).toBeDefined();
      expect(createdAnchor.href).toContain("/api/v1/links/my-slug/download-folder/folder-456/?view_session_id=view-123");
      expect(createdAnchor.getAttribute("download")).toBe("");

      vi.restoreAllMocks();
    });

    it("suppresses global toast.error when syncFolderToDatarooms fails with HTTP 400", async () => {
      const originalError = {
        response: {
          status: 400,
          data: { detail: "Syncing this folder would exceed the Dataroom storage limit of 10 MB." },
        },
        config: { url: "/folders/folder-1/sync-datarooms/", skipErrorToast: true },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(
        syncFolderToDatarooms("folder-1", { dataroom_folder_ids: ["df-1"] })
      ).rejects.toBe(originalError);

      expect(mockAdapter).toHaveBeenCalledWith(
        expect.objectContaining({ skipErrorToast: true })
      );
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("forwards config options including skipErrorToast in getDatarooms", async () => {
      const originalError = {
        response: { status: 500, data: { detail: "Server error" } },
        config: { url: "/datarooms/", skipErrorToast: true },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(
        getDatarooms(undefined, { skipErrorToast: true })
      ).rejects.toBe(originalError);

      expect(mockAdapter).toHaveBeenCalledWith(
        expect.objectContaining({ skipErrorToast: true })
      );
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("forwards config options including skipErrorToast in addContentToDataroom", async () => {
      const originalError = {
        response: {
          status: 400,
          data: { detail: "Adding these items would exceed the Dataroom storage limit." },
        },
        config: { url: "/datarooms/dr-1/add-content/", skipErrorToast: true },
      };
      mockAdapter.mockRejectedValue(originalError);

      await expect(
        addContentToDataroom(
          "dr-1",
          { folder_ids: ["folder-1"], document_ids: [], sync_folders: false },
          { skipErrorToast: true }
        )
      ).rejects.toBe(originalError);

      expect(mockAdapter).toHaveBeenCalledWith(
        expect.objectContaining({ skipErrorToast: true })
      );
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("translates sync-isolation 400 backend messages into localized strings", async () => {
      await i18n.changeLanguage("zh-hans");
      try {
        expect(
          getLocalizedErrorMessage("Cannot add a synced folder inside an already synced folder.")
        ).toBe("无法在已同步的文件夹内部再添加同步文件夹。");
        expect(
          getLocalizedErrorMessage("Cannot move a subfolder out of a synced folder tree.")
        ).toBe("无法将同步子文件夹移出所属的同步文件夹。");
        expect(
          getLocalizedErrorMessage("Cannot move a synced folder inside another synced folder.")
        ).toBe("无法将同步文件夹移入另一个同步文件夹。");
      } finally {
        await i18n.changeLanguage("en");
      }
    });
  });

  describe("Top Progress Bar Tracking", () => {
    let startSpy;
    let doneSpy;

    beforeEach(() => {
      topProgress.reset();
      startSpy = vi.spyOn(topProgress, "start");
      doneSpy = vi.spyOn(topProgress, "done");
    });

    afterEach(() => {
      startSpy.mockRestore();
      doneSpy.mockRestore();
      topProgress.reset();
    });

    it("tracks GET requests on success and non-401 error", async () => {
      mockAdapter.mockImplementationOnce((config) => Promise.resolve({ data: "ok", config }));
      await api.get("/documents/");
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);

      startSpy.mockClear();
      doneSpy.mockClear();

      mockAdapter.mockImplementationOnce((config) =>
        Promise.reject({
          response: { status: 500, data: { detail: "Server error" } },
          config,
        })
      );
      await expect(api.get("/documents/")).rejects.toBeDefined();
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);
    });

    it("skips POST requests, explicit skipProgressBar GETs, and getDocumentStatus polling", async () => {
      mockAdapter.mockImplementation((config) => Promise.resolve({ data: "ok", config }));

      await api.post("/documents/", { name: "test" });
      await api.get("/documents/", { skipProgressBar: true });
      await getDocumentStatus("doc-1");

      expect(startSpy).not.toHaveBeenCalled();
      expect(doneSpy).not.toHaveBeenCalled();
      expect(mockAdapter).toHaveBeenLastCalledWith(
        expect.objectContaining({
          url: "/documents/doc-1/status/",
          skipProgressBar: true,
        })
      );
    });

    it("tracks a 401 refresh + retry once without double-incrementing", async () => {
      localStorage.setItem("refresh_token", "test_refresh_token");

      mockAdapter.mockImplementationOnce((config) =>
        Promise.reject({
          response: { status: 401 },
          config,
        })
      );
      mockAdapter.mockImplementationOnce((config) =>
        Promise.resolve({ data: "retried-ok", config })
      );
      axios.post.mockResolvedValueOnce({
        data: { access: "new_access_token" },
      });

      const response = await api.get("/protected");
      expect(response.data).toBe("retried-ok");
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);
    });

    it("finishes progress cleanly when 401 refresh fails or refresh token is missing", async () => {
      // Missing refresh token
      mockAdapter.mockImplementationOnce((config) =>
        Promise.reject({
          response: { status: 401 },
          config,
        })
      );
      await expect(api.get("/protected")).rejects.toBeDefined();
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);

      startSpy.mockClear();
      doneSpy.mockClear();

      // Refresh request fails
      localStorage.setItem("refresh_token", "expired_refresh_token");
      mockAdapter.mockImplementationOnce((config) =>
        Promise.reject({
          response: { status: 401 },
          config,
        })
      );
      axios.post.mockRejectedValueOnce(new Error("Refresh failed"));

      await expect(api.get("/protected")).rejects.toThrow("Refresh failed");
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);
    });

    it("narrows 3rd config arg on getDocumentPreviewData and getShareLinkViewData so params cannot be clobbered", async () => {
      mockAdapter.mockImplementation((config) => Promise.resolve({ data: "ok", config }));

      await getDocumentPreviewData("doc-1", "ver-2", {
        skipProgressBar: true,
        params: { version_id: "clobbered" },
      });
      expect(mockAdapter).toHaveBeenLastCalledWith(
        expect.objectContaining({
          url: "/documents/doc-1/preview-data/",
          params: { version_id: "ver-2" },
          skipProgressBar: true,
        })
      );

      await getShareLinkViewData(
        "slug-1",
        { dataroomDocumentId: "ddoc-1" },
        { skipProgressBar: true, params: { dataroom_document_id: "clobbered" } }
      );
      expect(mockAdapter).toHaveBeenLastCalledWith(
        expect.objectContaining({
          url: "/links/slug-1/view-data/",
          params: { dataroom_document_id: "ddoc-1" },
          skipProgressBar: true,
        })
      );

      expect(startSpy).not.toHaveBeenCalled();
      expect(doneSpy).not.toHaveBeenCalled();
    });
  });
});
