import axios from 'axios';
import { toast } from 'sonner';
import { getLocalizedErrorMessage } from '../utils/errorTranslator';
import { topProgress } from '../lib/topProgress';

const shouldTrackProgress = (config) => {
  if (!config || config.skipProgressBar) return false;
  const method = (config.method || 'get').toLowerCase();
  return method === 'get';
};

const startRequestProgress = (config) => {
  if (shouldTrackProgress(config) && !config._progressToken) {
    config._progressToken = topProgress.start();
  }
};

const finishRequestProgress = (config) => {
  if (config?._progressToken) {
    const token = config._progressToken;
    config._progressToken = null;
    topProgress.done(token);
  }
};

const api = axios.create({
  baseURL: '/api/v1',
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor to add the auth token header and language preference to requests
api.interceptors.request.use(
  (config) => {
    const lang = localStorage.getItem('i18nextLng') || 'en';
    config.headers['Accept-Language'] = lang;
    const accessToken = localStorage.getItem('access_token');
    if (accessToken) {
      config.headers.Authorization = `Bearer ${accessToken}`;
    }
    startRequestProgress(config);
    return config;
  },
  (error) => {
    finishRequestProgress(error?.config);
    return Promise.reject(error);
  }
);

// --- Token Refresh Logic with Race Condition Prevention ---
let isRefreshing = false;
let failedQueue = [];

const processQueue = (error, token = null) => {
  failedQueue.forEach(prom => {
    if (error) {
      prom.reject(error);
    } else {
      prom.resolve(token);
    }
  });
  failedQueue = [];
};

const readBlobText = (blob) => {
  if (typeof blob.text === 'function') {
    return blob.text();
  }
  if (typeof FileReader !== 'undefined') {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reject;
      reader.readAsText(blob);
    });
  }
  return Promise.resolve('');
};

// Response interceptor to handle 401 errors and token refresh
api.interceptors.response.use(
  (response) => {
    finishRequestProgress(response?.config);
    return response;
  },
  async (error) => {
    // If the error response body is a Blob (e.g. from responseType: 'blob' requests),
    // parse it so error details and protectionType can be read as JSON.
    if (
      error.response?.data instanceof Blob ||
      (error.response?.data && typeof error.response.data === 'object' && typeof error.response.data.size === 'number')
    ) {
      try {
        const text = await readBlobText(error.response.data);
        try {
          error.response.data = JSON.parse(text);
        } catch {
          if (text) {
            error.response.data = { detail: text };
          }
        }
      } catch (e) {
        // Fallback: leave as Blob
      }
    }

    const originalRequest = error.config;

    const isPublicProtectionError =
      error.response?.status === 401 &&
      ['password', 'email', 'nda'].includes(error.response?.data?.protectionType);

    const isViewDataProtectionPrompt =
      error.response?.status === 401 &&
      originalRequest?.url?.includes('/view-data/') &&
      ['password', 'email', 'nda'].includes(error.response?.data?.protectionType);
          
    // Check if the error is 401, not a retry, and not from a token-related endpoint or public link protect prompt
    if (
      error.response?.status === 401 &&
      !originalRequest?._retry &&
      !originalRequest?.url?.includes('/token') &&
      !isPublicProtectionError
    ) {
      if (isRefreshing) {
        // If a refresh is already in progress, queue this request
        return new Promise((resolve, reject) => {
          failedQueue.push({ resolve, reject });
        })
          .then(token => {
            originalRequest.headers['Authorization'] = 'Bearer ' + token;
            return api(originalRequest);
          })
          .catch((err) => {
            finishRequestProgress(originalRequest);
            return Promise.reject(err);
          });
      }

      originalRequest._retry = true;
      isRefreshing = true;

      const isPublicRoute =
        typeof window !== 'undefined' &&
        (window.location?.pathname?.startsWith('/view/') ||
         window.location?.pathname?.startsWith('/upload/'));

      const normalizedUrl = (originalRequest?.url || '').replace(/^(\/api\/v1)?\//, '');
      const isPublicEndpoint =
        normalizedUrl.startsWith('links/') ||
        normalizedUrl.startsWith('public/') ||
        normalizedUrl.startsWith('view-sessions/');

      const isPublicViewer = isPublicRoute || isPublicEndpoint;

      const refreshToken = localStorage.getItem('refresh_token');
      if (!refreshToken) {
        isRefreshing = false;
        localStorage.removeItem('access_token');
        localStorage.removeItem('refresh_token');

        if (!isPublicViewer && typeof window !== 'undefined') {
          window.location.href = '/login';
        } else {
          const errorMessage = getLocalizedErrorMessage(error);
          if (!isViewDataProtectionPrompt && !error.config?.skipErrorToast && errorMessage) {
            toast.error(errorMessage);
          }
        }
        finishRequestProgress(originalRequest);
        return Promise.reject(error);
      }

      return new Promise((resolve, reject) => {
        axios.post('/api/v1/token/refresh/', { refresh: refreshToken })
          .then(({ data }) => {
            localStorage.setItem('access_token', data.access);
            if (data.refresh) localStorage.setItem('refresh_token', data.refresh);
            
            api.defaults.headers.common['Authorization'] = 'Bearer ' + data.access;
            originalRequest.headers['Authorization'] = 'Bearer ' + data.access;
            
            processQueue(null, data.access);
            resolve(api(originalRequest));
          })
          .catch((err) => {
            processQueue(err, null);
            localStorage.removeItem('access_token');
            localStorage.removeItem('refresh_token');
            if (!isPublicViewer && typeof window !== 'undefined') {
              window.location.href = '/login';
            } else {
              const errorMessage = getLocalizedErrorMessage(error);
              if (!isViewDataProtectionPrompt && !error.config?.skipErrorToast && errorMessage) {
                toast.error(errorMessage);
              }
            }
            finishRequestProgress(originalRequest);
            reject(err);
          })
          .finally(() => {
            isRefreshing = false;
          });
      });
    }

    // For other errors, show a toast, preferring translated/mapped error messages.
    const errorMessage = getLocalizedErrorMessage(error);

    // Avoid showing an error toast for sequential gate prompts on the viewer page or explicit opt-outs.
    if (!isViewDataProtectionPrompt && !error.config?.skipErrorToast && errorMessage) {
      toast.error(errorMessage);
    }

    finishRequestProgress(error?.config);
    return Promise.reject(error);
  }
);

export const uploadDocument = async (file, path, onProgress) => {
  // Path contract with backend:
  // - root-relative virtual path only (no leading '/')
  // - examples: "foo.txt", "folder/sub/file.pdf"
  // Step 1: Request an upload URL from the backend
  const requestResponse = await api.post('/uploads/document/request/', {
    file_name: file.name,
    file_size: file.size,
    path: path || null,
  });

  const { upload_url, storage_key, unique_name } = requestResponse.data;

  // Step 2: Upload the file directly to the file server
  // We use axios directly here because the URL is not relative to the API base,
  // and we don't need the auth interceptors for this pre-signed URL.
  await axios.put(upload_url, file, {
    headers: {
      'Content-Type': file.type,
    },
    onUploadProgress: (progressEvent) => {
      const percentCompleted = Math.round((progressEvent.loaded * 100) / progressEvent.total);
      if (onProgress) {
        onProgress(percentCompleted);
      }
    },
  });

  // Step 3: Finalize the upload with the backend
  return api.post('/uploads/document/finalize/', {
    storage_key,
    unique_name,
    content_type: file.type,
    path: path || null,
  });
};

export const uploadNewVersion = async (documentId, file) => {
  // Step 1: Request an upload URL
  const requestResponse = await api.post(`/uploads/document/${documentId}/versions/request/`, {
    file_name: file.name,
    file_size: file.size,
  });

  const { upload_url, storage_key } = requestResponse.data;

  // Step 2: Upload the file directly to the file server
  await axios.put(upload_url, file, {
    headers: {
      'Content-Type': file.type,
    },
  });

  // Step 3: Finalize the upload
  return api.post(`/uploads/document/${documentId}/versions/finalize/`, {
    storage_key,
    content_type: file.type,
    file_name: file.name,
  });
};

export const getFolderContents = (id) => api.get(`/folders/${id}/`);

export const getRootFolderContents = () => api.get('/folders/');

export const getRootFolderId = () => api.get('/folders/root/');

export const createFolder = (name, parentId = null) => api.post('/folders/', { name, parent: parentId });

export const ensureFolderPaths = (paths, parentPath = null) =>
  // `paths` and `parentPath` are root-relative folder paths (no leading '/').
  api.post('/folders/ensure-paths/', { paths, parent_path: parentPath });

export const getDocuments = (params = {}) => api.get('/documents/', { params });

export const searchFolders = (params = {}) => api.get('/folders/search/', { params });

export const syncFolderToDatarooms = (folderId, data = {}) =>
  api.post(`/folders/${folderId}/sync-datarooms/`, data, { skipErrorToast: true });

export const deleteDocument = (id) => api.delete(`/documents/${id}/`);

export const copyDocument = (id) => api.post(`/documents/${id}/copy/`);

export const deleteFolder = (id) => api.delete(`/folders/${id}/`);

export const renameDocument = (id, name) => api.patch(`/documents/${id}/`, { name });

export const updateDocumentDescription = (id, description) => api.patch(`/documents/${id}/`, { description });

export const renameFolder = (id, name) => api.patch(`/folders/${id}/`, { name });

export const updateDocument = (id, data) => api.patch(`/documents/${id}/`, data);

export const updateFolder = (id, data) => api.patch(`/folders/${id}/`, data);

export const deleteMultipleDocuments = (ids) => {
  const promises = ids.map((id) => deleteDocument(id));
  return Promise.allSettled(promises);
};

export const deleteMultipleFolders = (ids) => {
  const promises = ids.map((id) => deleteFolder(id));
  return Promise.allSettled(promises);
};

export const moveItems = ({ documentIds, folderIds, destinationFolderId }) => {
  return api.post('/actions/move/', {
    document_ids: documentIds,
    folder_ids: folderIds,
    destination_folder_id: destinationFolderId,
  });
};

export const getDocumentPreviewData = (id, versionId = null, { skipProgressBar } = {}) => {
  const params = {};
  if (versionId) params.version_id = versionId;
  return api.get(`/documents/${id}/preview-data/`, {
    params,
    ...(skipProgressBar !== undefined ? { skipProgressBar } : {}),
  });
};

export const rebuildDocumentPreview = (id, versionId = null, { force = false } = {}) => {
  const data = {};
  if (versionId) data.version_id = versionId;
  if (force) data.force = true;
  return api.post(`/documents/${id}/rebuild-preview/`, data);
};

export const promoteDocumentVersion = (documentId, versionId) =>
  api.post(`/documents/${documentId}/promote_version/`, { version_id: versionId });

export const getDocumentVersions = (documentId, page = 1) =>
  api.get(`/documents/${documentId}/versions/`, { params: { page } });

export const getDocumentDownloadUrl = (id) => api.get(`/documents/${id}/download/`);

export const getDocumentDetails = (id) => api.get(`/documents/${id}/`);

export const getDocumentStatus = (id) => api.get(`/documents/${id}/status/`, { skipProgressBar: true });

export const getDocumentViews = (documentId, page = 1) =>
  api.get(`/documents/${documentId}/view-sessions/?page=${page}`);

export const getDocumentStats = (documentId) => api.get(`/documents/${documentId}/stats/`);

export const createShareLink = (data) => api.post('/share-links/', data);

export const updateShareLink = (id, data) => api.patch(`/share-links/${id}/`, data);

export const deleteShareLink = (id) => api.delete(`/share-links/${id}/`);

export const getShareLinkDetails = (id) => api.get(`/share-links/${id}/`);

export const getShareLinkViewSessions = (linkId, page = 1) =>
  api.get(`/share-links/${linkId}/view-sessions/?page=${page}`);

export const generateShareLinkPreview = (id) => api.post(`/share-links/${id}/preview/`);

export const sendShareLinkEmail = (id, data, config = {}) =>
  api.post(`/share-links/${id}/send-email/`, data, config);

export const getShareLinkViewData = (
  slug,
  {
    previewToken = null,
    accessToken = null,
    dataroomDocumentId = null,
    parentId = null,
    limit = null,
    offset = null,
    viewSessionId = null,
  } = {},
  { skipProgressBar } = {}
) => {
  const params = {};
  if (previewToken) params.previewToken = previewToken;
  if (accessToken) params.accessToken = accessToken;
  if (dataroomDocumentId) params.dataroom_document_id = dataroomDocumentId;
  if (parentId) params.parent_id = parentId;
  if (limit !== null && limit !== undefined) params.limit = limit;
  if (offset !== null && offset !== undefined) params.offset = offset;
  if (viewSessionId) params.view_session_id = viewSessionId;
  return api.get(`/links/${slug}/view-data/`, {
    params,
    ...(skipProgressBar !== undefined ? { skipProgressBar } : {}),
  });
};

export const getShareLinkPublicMeta = (slug) =>
  api.get(`/links/${slug}/public-meta/`);

export const verifyShareLinkPassword = (slug, password) =>
  api.post(`/links/${slug}/verify-password/`, { password });

export const acceptShareLinkNda = (slug, data) =>
  api.post(`/links/${slug}/accept-nda/`, data);

export const requestShareLinkAccess = (slug, email, ref = null) => {
  const payload = { email };
  if (ref) {
    payload.ref = ref;
  }
  return api.post(`/links/${slug}/request-access/`, payload);
};

export const confirmShareLinkEmailAccess = (slug, token) =>
  api.post(`/links/${slug}/verify-access-token/confirm/`, { token });

export const requestExternalSignUpload = (slug, data, config = {}) =>
  api.post(`/links/${slug}/external-sign/upload-request/`, data, config);

export const finalizeExternalSignUpload = (slug, data, config = {}) =>
  api.post(`/links/${slug}/external-sign/upload-finalize/`, data, config);

export const getDocumentExternalSignatures = (documentId) =>
  api.get(`/documents/${documentId}/external-signatures/`);

export const getExternalSignatureDownloadUrl = (submissionId) =>
  api.get(`/external-signatures/${submissionId}/download/`);

export const acceptExternalSignature = (submissionId, data) =>
  api.post(`/external-signatures/${submissionId}/accept/`, data);

export const requestExternalSignatureCorrection = (submissionId, data) =>
  api.post(`/external-signatures/${submissionId}/request-correction/`, data);

export const deleteExternalSignature = (submissionId) =>
  api.delete(`/external-signatures/${submissionId}/`);

export const getPublicQnaThreads = (
  slug,
  {
    viewSessionId,
    dataroomDocumentId = null,
    dataroomFolderId = null,
  } = {}
) => {
  const params = {};
  if (viewSessionId) params.view_session_id = viewSessionId;
  if (dataroomDocumentId) params.dataroom_document_id = dataroomDocumentId;
  if (dataroomFolderId) params.dataroom_folder_id = dataroomFolderId;
  return api.get(`/links/${slug}/qna-threads/`, { params });
};

export const getPublicQnaSummary = (
  slug,
  {
    viewSessionId,
    dataroomDocumentId = null,
    dataroomFolderId = null,
  } = {}
) => {
  const params = {};
  if (viewSessionId) params.view_session_id = viewSessionId;
  if (dataroomDocumentId) params.dataroom_document_id = dataroomDocumentId;
  if (dataroomFolderId) params.dataroom_folder_id = dataroomFolderId;
  return api.get(`/links/${slug}/qna-summary/`, { params });
};

export const createPublicQnaThread = (
  slug,
  {
    viewSessionId,
    subject,
    body,
    dataroomDocumentId = null,
    dataroomFolderId = null,
  }
) => {
  const payload = {
    view_session_id: viewSessionId,
    subject,
    body,
  };
  if (dataroomDocumentId) payload.dataroom_document_id = dataroomDocumentId;
  if (dataroomFolderId) payload.dataroom_folder_id = dataroomFolderId;
  return api.post(`/links/${slug}/qna-threads/`, payload);
};

export const getPublicQnaMessages = (slug, threadId, { viewSessionId } = {}) => {
  const params = {};
  if (viewSessionId) params.view_session_id = viewSessionId;
  return api.get(`/links/${slug}/qna-threads/${threadId}/messages/`, { params });
};

export const createPublicQnaMessage = (slug, threadId, { viewSessionId, body }) =>
  api.post(`/links/${slug}/qna-threads/${threadId}/messages/`, {
    view_session_id: viewSessionId,
    body,
  });

export const getOwnerQnaThreads = ({
  documentId = null,
  dataroomId = null,
  shareLinkId = null,
  status = null,
} = {}) => {
  const params = {};
  if (documentId) params.document_id = documentId;
  if (dataroomId) params.dataroom_id = dataroomId;
  if (shareLinkId) params.share_link_id = shareLinkId;
  if (status && status !== 'all') params.status = status;
  return api.get('/qna-threads/', { params });
};

export const updateOwnerQnaThreadStatus = (threadId, status) =>
  api.patch(`/qna-threads/${threadId}/`, { status });

export const createOwnerQnaThread = ({
  shareLinkId,
  subject,
  body,
  dataroomDocumentId = null,
  dataroomFolderId = null,
}) => {
  const payload = {
    share_link_id: shareLinkId,
    subject,
    body,
  };
  if (dataroomDocumentId) payload.dataroom_document_id = dataroomDocumentId;
  if (dataroomFolderId) payload.dataroom_folder_id = dataroomFolderId;
  return api.post('/qna-threads/', payload);
};

export const createOwnerQnaMessage = (threadId, body) =>
  api.post(`/qna-threads/${threadId}/messages/`, { body });

export const createViewSession = (data) => api.post('/view-sessions/', data);

export const recordDataroomVisit = (viewId, { dataroomDocumentId, dataroomFolderId }) => {
  const payload = {};
  if (dataroomDocumentId) {
    payload.dataroom_document_id = dataroomDocumentId;
  } else if (dataroomFolderId) {
    payload.dataroom_folder_id = dataroomFolderId;
  }
  return api.post(`/view-sessions/${viewId}/record-visit/`, payload);
};

export const recordPageView = (data, useBeacon = false) => {
  const payload = JSON.stringify(data);
  const url = `${api.defaults.baseURL}/page-views/record/`;

  // Use sendBeacon for maximum reliability during page unload
  if (useBeacon && navigator.sendBeacon) {
    const blob = new Blob([payload], { type: 'application/json' });
    navigator.sendBeacon(url, blob);
    return Promise.resolve(); // Return a resolved promise
  }

  // Fallback to fetch with keepalive for other scenarios
  return fetch(url, {
    method: 'POST',
    body: payload,
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    keepalive: true, // Critical for page unload scenarios
  });
};

export const recordLinkClick = (data, useBeacon = false) => {
  const payload = JSON.stringify(data);
  const url = `${api.defaults.baseURL}/link-clicks/record/`;

  // Use sendBeacon for maximum reliability during page unload
  if (useBeacon && navigator.sendBeacon) {
    const blob = new Blob([payload], { type: 'application/json' });
    navigator.sendBeacon(url, blob);
    return Promise.resolve();
  }

  return fetch(url, {
    method: 'POST',
    body: payload,
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    keepalive: true,
  });
};


export const getUser = (id) => api.get(`/users/${id}/`);

export const setPassword = (data) => api.post('/users/set-password/', data);

export const updateUser = (id, data) => {
  const config = {};
  if (data instanceof FormData) {
    // When sending FormData, we must let axios set the Content-Type header
    // itself so it can include the boundary.
    config.headers = {
      'Content-Type': 'multipart/form-data',
    };
  }
  return api.patch(`/users/${id}/`, data, config);
};

// Analytics
export const getDashboardSummary = () => api.get('/analytics/dashboard/');
export const getDailyVisits = () => api.get('/analytics/daily-visits/');
export const getAllActiveLinks = (page = 1) => api.get(`/analytics/links/?page=${page}`);
export const getAllViewSessions = (page = 1) => api.get(`/analytics/view-sessions/?page=${page}`);
export const getViewSessionDetail = (id) => api.get(`/analytics/view-sessions/${id}/`);

// Automations
export const getAutomations = () => api.get('/automations/');
export const createAutomation = (data) => api.post('/automations/', data);
export const updateAutomation = (id, data) => api.patch(`/automations/${id}/`, data);
export const deleteAutomation = (id) => api.delete(`/automations/${id}/`);

export const getAutomationDestinations = () => api.get('/automation-destinations/');
export const createAutomationDestination = (data) => api.post('/automation-destinations/', data);
export const updateAutomationDestination = (id, data) => api.patch(`/automation-destinations/${id}/`, data);
export const deleteAutomationDestination = (id) => api.delete(`/automation-destinations/${id}/`);

export const getAutomationDeliveries = ({ ruleId = null, destinationId = null, page = 1 } = {}) => {
  const params = {};
  if (ruleId) params.rule_id = ruleId;
  if (destinationId) params.destination_id = destinationId;
  params.page = page;
  return api.get('/automation-deliveries/', { params });
};
export const replayAutomationDelivery = (deliveryId) =>
  api.post(`/automation-deliveries/${deliveryId}/replay/`);

export const getShareLinks = () => api.get('/share-links/');
export const getPersonalManagedLinks = (params) => api.get('/share-links/manage/', { params });

// Cloud Imports
export const getCloudProviders = () => api.get('/cloud/providers/');

export const getCloudConnections = () => api.get('/cloud/connections/');

export const deleteCloudConnection = (connectionId) => api.delete(`/cloud/connections/${connectionId}/`);

export const getDropboxConnectUrl = () => api.get('/cloud/connect/dropbox/');

export const getGoogleDriveConnectUrl = () => api.get('/cloud/connect/google_drive/');

export const getNextcloudConnectUrl = () => api.get('/cloud/connect/nextcloud/');

export const completeDropboxConnect = ({ code, state }) =>
  api.post('/cloud/callback/dropbox/', { code, state });

export const completeGoogleDriveConnect = ({ code, state }) =>
  api.post('/cloud/callback/google_drive/', { code, state });

export const completeNextcloudConnect = ({ code, state }) =>
  api.post('/cloud/callback/nextcloud/', { code, state });

export const listCloudFiles = (connectionId, path = '/') =>
  api.get(`/cloud/connections/${connectionId}/list/`, { params: { path } });

export const importCloudFile = (connectionId, { fileId, fileName, fileSize }) =>
  api.post(`/cloud/connections/${connectionId}/import/`, {
    file_id: fileId,
    file_name: fileName,
    file_size: fileSize,
  });

export const refreshCloudDocument = (documentId) =>
  api.post(`/cloud/documents/${documentId}/refresh/`);

export const importCloudVersion = (documentId, { connectionId, fileId, fileName, fileSize }) =>
  api.post(`/cloud/documents/${documentId}/import_version/`, {
    connection_id: connectionId,
    file_id: fileId,
    file_name: fileName,
    file_size: fileSize,
  });

// Datarooms
export const getDatarooms = (params, config = {}) =>
  api.get('/datarooms/', { params, ...config });
export const searchDataroomContent = (dataroomId, query) => api.get(`/datarooms/${dataroomId}/search/`, { params: { q: query } });
export const getDataroom = (id, params) => api.get(`/datarooms/${id}/`, { params });
export const createDataroom = (data) => api.post('/datarooms/', data);
export const createDataroomFolder = (data) => api.post('/dataroom-folders/', data);
export const renameDataroomFolder = (id, name) => api.patch(`/dataroom-folders/${id}/`, { name });
export const renameDataroomDocument = (id, name) => api.patch(`/dataroom-documents/${id}/`, { name });
export const updateDataroomFolder = (id, data) => api.patch(`/dataroom-folders/${id}/`, data);
export const unlinkDataroomFolder = (id) => api.post(`/dataroom-folders/${id}/unlink/`);
export const updateDataroomDocument = (id, data) => api.patch(`/dataroom-documents/${id}/`, data);
export const updateDataroom = (id, data) => api.patch(`/datarooms/${id}/`, data);
export const getDataroomCollaborators = (dataroomId) => api.get(`/datarooms/${dataroomId}/collaborators/`);
export const addDataroomCollaborators = (dataroomId, data) => api.post(`/datarooms/${dataroomId}/collaborators/`, data);
export const removeDataroomCollaborator = (dataroomId, userId) => api.delete(`/datarooms/${dataroomId}/collaborators/${userId}/`);
export const transferDataroomOwnership = (dataroomId, newOwnerId) => api.post(`/datarooms/${dataroomId}/transfer-ownership/`, { new_owner_id: newOwnerId });
export const getEligibleCollaborators = (dataroomId, query = '') => api.get(`/datarooms/${dataroomId}/eligible-collaborators/`, { params: query ? { q: query } : {} });
export const updateDataroomBranding = (id, {
  name,
  bannerFile,
  removeBanner = false,
  bannerMode,
  logoMode,
  brandLogoOverrideFile,
  removeBrandLogoOverride = false,
  brandPrimaryColor,
  brandSecondaryColor,
  brandAccentColor,
  showFileIndex,
  enableQna,
  storageQuotaMb,
}) => {
  const formData = new FormData();
  if (name !== undefined) {
    formData.append('name', name);
  }
  if (bannerFile) {
    formData.append('branding_banner', bannerFile);
  }
  formData.append('remove_branding_banner', removeBanner ? 'true' : 'false');
  if (bannerMode !== undefined) {
    formData.append('banner_mode', bannerMode);
  }
  if (logoMode !== undefined) {
    formData.append('logo_mode', logoMode);
  }
  if (brandLogoOverrideFile) {
    formData.append('brand_logo_override', brandLogoOverrideFile);
  }
  formData.append('remove_brand_logo_override', removeBrandLogoOverride ? 'true' : 'false');
  if (brandPrimaryColor !== undefined) {
    formData.append('brand_primary_color', brandPrimaryColor || '');
  }
  if (brandSecondaryColor !== undefined) {
    formData.append('brand_secondary_color', brandSecondaryColor || '');
  }
  if (brandAccentColor !== undefined) {
    formData.append('brand_accent_color', brandAccentColor || '');
  }
  if (showFileIndex !== undefined) {
    formData.append('show_file_index', showFileIndex ? 'true' : 'false');
  }
  if (enableQna !== undefined) {
    formData.append('enable_qna', enableQna ? 'true' : 'false');
  }
  if (storageQuotaMb !== undefined) {
    formData.append('storage_quota_mb', storageQuotaMb);
  }
  return api.patch(`/datarooms/${id}/`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};
export const getDataroomBannerImages = (dataroomId) => api.get(`/datarooms/${dataroomId}/banner-images/`);
export const createDataroomBannerImage = (dataroomId, { image, caption, position }) => {
  const formData = new FormData();
  formData.append('image', image);
  if (caption !== undefined && caption !== null) {
    formData.append('caption', caption);
  }
  if (position !== undefined && position !== null) {
    formData.append('position', position);
  }
  return api.post(`/datarooms/${dataroomId}/banner-images/`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};
export const updateDataroomBannerImage = (dataroomId, bannerId, data) =>
  api.patch(`/datarooms/${dataroomId}/banner-images/${bannerId}/`, data);
export const deleteDataroomBannerImage = (dataroomId, bannerId) =>
  api.delete(`/datarooms/${dataroomId}/banner-images/${bannerId}/`);
export const reorderDataroomBannerImages = (dataroomId, items) =>
  api.post(`/datarooms/${dataroomId}/banner-images/reorder/`, items);
export const deleteDataroom = (id) => api.delete(`/datarooms/${id}/`);
export const upgradeDataroomStorage = (id) => api.post(`/datarooms/${id}/upgrade-storage/`);
export const addContentToDataroom = (id, data, config = {}) =>
  api.post(`/datarooms/${id}/add-content/`, data, config);
export const removeContentFromDataroom = (id, data) => api.post(`/datarooms/${id}/remove-content/`, data);
export const moveDataroomContent = (id, data) => api.post(`/datarooms/${id}/move-content/`, data);
export const reorderDataroomItems = (id, data) => api.post(`/datarooms/${id}/reorder-items/`, data);
export const ensureDataroomFolderPaths = (dataroomId, paths, parentFolderId = null) =>
  api.post(`/datarooms/${dataroomId}/ensure-paths/`, { paths, parent_folder_id: parentFolderId });

export const uploadDataroomDocument = async (dataroomId, file, destinationFolderId = null, path = null, onProgress = null) => {
  const requestResponse = await api.post(`/datarooms/${dataroomId}/uploads/request/`, {
    file_name: file.name,
    file_size: file.size,
    destination_folder_id: destinationFolderId || null,
    path: path || null,
  });

  const { upload_url, storage_key, unique_name } = requestResponse.data;

  await axios.put(upload_url, file, {
    headers: {
      'Content-Type': file.type || 'application/octet-stream',
    },
    onUploadProgress: (progressEvent) => {
      if (onProgress && progressEvent.total) {
        const percentCompleted = Math.round((progressEvent.loaded * 100) / progressEvent.total);
        onProgress(percentCompleted);
      }
    },
  });

  return api.post(`/datarooms/${dataroomId}/uploads/finalize/`, {
    storage_key,
    unique_name,
    content_type: file.type || 'application/octet-stream',
    destination_folder_id: destinationFolderId || null,
    path: path || null,
  });
};
export const getDataroomFolderContents = (folderId) => api.get(`/dataroom-folders/${folderId}/`);
export const getShareLinksForDataroom = (dataroomId) => api.get(`/share-links/?dataroom_id=${dataroomId}`);
export const updateDataroomLinkSettings = (linkId, settings) => api.patch(`/share-links/${linkId}/dataroom-settings/`, settings);
export const getDataroomViewSessions = (dataroomId, page = 1) => api.get(`/datarooms/${dataroomId}/view-sessions/?page=${page}`);
export const getDataroomStats = (dataroomId) => api.get(`/datarooms/${dataroomId}/stats/`);

export const downloadDataroomFolder = (slug, folderId, viewSessionId = null) => {
  const params = new URLSearchParams();
  if (viewSessionId) {
    params.set('view_session_id', viewSessionId);
  }
  const queryString = params.toString() ? `?${params.toString()}` : '';
  const downloadUrl = `/api/v1/links/${slug}/download-folder/${folderId}/${queryString}`;
  const link = document.createElement('a');
  link.href = downloadUrl;
  link.setAttribute('download', '');
  document.body.appendChild(link);
  link.click();
  link.remove();
};

export const downloadDataroomArchive = (slug, viewSessionId = null) => {
  const params = new URLSearchParams();
  if (viewSessionId) {
    params.set('view_session_id', viewSessionId);
  }
  const queryString = params.toString() ? `?${params.toString()}` : '';
  const downloadUrl = `/api/v1/links/${slug}/download-dataroom/${queryString}`;
  const link = document.createElement('a');
  link.href = downloadUrl;
  link.setAttribute('download', '');
  document.body.appendChild(link);
  link.click();
  link.remove();
};

// File Requests
export const getFileRequests = (page = 1) => api.get(`/file-requests/?page=${page}`);
export const getFileRequest = (id) => api.get(`/file-requests/${id}/`);
export const sendFileRequestEmail = (id, data, config = {}) =>
  api.post(`/file-requests/${id}/send-email/`, data, config);
export const getSupportedLanguages = () => api.get('/languages/');
export const createFileRequest = (data) => api.post('/file-requests/', data);
export const updateFileRequest = (id, data) => api.patch(`/file-requests/${id}/`, data);
export const deleteFileRequest = (id) => api.delete(`/file-requests/${id}/`);

// Public File Requests
export const getPublicFileRequest = (slug) => api.get(`/public/file-requests/${slug}/`);
export const requestPublicUpload = (slug, data) => api.post(`/public/file-requests/${slug}/request-upload/`, data);
export const finalizePublicUpload = (slug, data) => api.post(`/public/file-requests/${slug}/finalize-upload/`, data);

export const listCloudFolders = (connectionId, path = '/') =>
  api.get(`/cloud/connections/${connectionId}/folders/`, { params: { path } });

export const exportFileRequestUploads = (requestId, data) =>
  api.post(`/file-requests/${requestId}/exports/`, data);

export const getFileRequestExports = (requestId) =>
  api.get(`/file-requests/${requestId}/exports/`);


// Admin
export const getAdminBranding = () => api.get('/admin/organization/');
export const updateAdminBranding = (data) => api.patch('/admin/organization/', data, {
  headers: { 'Content-Type': 'multipart/form-data' }
});
export const getAdminSettings = () => api.get('/admin/settings/');
export const updateAdminSetting = (key, value) => api.patch(`/admin/settings/${key}/`, { value });
export const getAdminUsers = (params = 1) => {
  const queryParams = typeof params === 'number' ? { page: params } : params;
  return api.get('/admin/users/', { params: queryParams });
};
export const exportAdminUsers = (params = {}) => {
  return api.get('/admin/users/export/', {
    params,
    responseType: 'blob',
  });
};
export const getAdminUserDetails = (id) => api.get(`/admin/users/${id}/`);
export const getAdminUserShareLinks = (id, page = 1) => api.get(`/admin/users/${id}/share-links/?page=${page}`);
export const getAdminUserDatarooms = (id, page = 1) => api.get(`/admin/users/${id}/datarooms/?page=${page}`);
export const createAdminUser = (data) => api.post('/admin/users/', data);
export const updateAdminUser = (id, data) => api.patch(`/admin/users/${id}/`, data);
export const deleteAdminUser = (id) => api.delete(`/admin/users/${id}/`);
export const recalculateAdminUserQuota = (id) => api.post(`/admin/users/${id}/recalculate-quota/`);
export const resetAdminUserPassword = (id, data) => api.post(`/admin/users/${id}/reset-password/`, data);
export const getAdminLoginActivities = (page = 1) => api.get(`/admin/login-activities/?page=${page}`);
export const getAdminSecurityThreatEvents = ({ page = 1, status = '', severity = '', eventType = '' } = {}) => {
  const params = { page };
  if (status) params.status = status;
  if (severity) params.severity = severity;
  if (eventType) params.event_type = eventType;
  return api.get('/admin/security-threat-events/', { params });
};
export const getAdminDatarooms = (params = {}) => api.get('/admin/datarooms/', { params });
export const getAdminDataroom = (id) => api.get(`/admin/datarooms/${id}/`);
export const updateAdminDataroom = (id, data) => api.patch(`/admin/datarooms/${id}/`, data);
export const deleteAdminDataroom = (id) => api.delete(`/admin/datarooms/${id}/`);
export const getAdminLinks = (params = {}) => api.get('/admin/links/', { params });
export const getAdminLink = (id) => api.get(`/admin/links/${id}/`);
export const updateAdminLink = (id, data) => api.patch(`/admin/links/${id}/`, data);
export const deleteAdminLink = (id) => api.delete(`/admin/links/${id}/`);
export const transferAdminDataroomOwnership = (id, newOwnerId) =>
  api.post(`/admin/datarooms/${id}/transfer-ownership/`, { new_owner_id: newOwnerId });
export const upgradeAdminDataroomStorage = (id) =>
  api.post(`/admin/datarooms/${id}/upgrade-storage/`);
export const getAdminDataroomCollaborators = (id) =>
  api.get(`/admin/datarooms/${id}/collaborators/`);
export const addAdminDataroomCollaborators = (id, data) =>
  api.post(`/admin/datarooms/${id}/collaborators/`, data);
export const removeAdminDataroomCollaborator = (id, userId) =>
  api.delete(`/admin/datarooms/${id}/collaborators/${userId}/`);
export const getAdminEligibleCollaborators = (id, query = '') =>
  api.get(`/admin/datarooms/${id}/eligible-collaborators/`, { params: query ? { q: query } : {} });
    
// Trash
export const getTrashItems = (page = 1) => api.get(`/trash/?page=${page}`);
export const restoreTrashItem = (id) => api.post(`/trash/${id}/restore/`);
export const permanentDeleteTrashItem = (id) => api.delete(`/trash/${id}/permanent/`);
export const emptyTrash = () => api.delete('/trash/empty/');

// API Keys
export const getApiKeys = () => api.get('/api-keys/');
export const createApiKey = (data) => api.post('/api-keys/', data);
export const deleteApiKey = (id) => api.delete(`/api-keys/${id}/`);

// Paperless-ngx Integration
export const getAdminPaperlessConnection = () => api.get('/admin/integrations/paperless/');
export const updateAdminPaperlessConnection = (data) => api.put('/admin/integrations/paperless/', data);
export const deleteAdminPaperlessConnection = () => api.delete('/admin/integrations/paperless/');
export const testAdminPaperlessConnection = (data = {}) => api.post('/admin/integrations/paperless/test/', data);
export const getAdminPaperlessTags = () => api.get('/admin/integrations/paperless/tags/');
export const getPaperlessOptions = (params = {}) => api.get('/integrations/paperless/options/', { params });
export const archiveExternalSignatureToPaperless = (submissionId, data) =>
  api.post(`/external-signatures/${submissionId}/archive/paperless/`, data);
export const getExternalSignaturePaperlessArchive = (submissionId, { sync = false } = {}) =>
  api.get(`/external-signatures/${submissionId}/archive/paperless/`, {
    params: sync ? { sync: true } : {},
  });
export const archiveDocumentToPaperless = (documentId, data) =>
  api.post(`/documents/${documentId}/archive/paperless/`, data);
export const getDocumentPaperlessArchive = (documentId, { sync = false } = {}) =>
  api.get(`/documents/${documentId}/archive/paperless/`, {
    params: sync ? { sync: true } : {},
  });

export default api;
