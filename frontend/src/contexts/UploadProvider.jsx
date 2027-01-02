import { createContext, useContext, useState, useCallback, useMemo, useEffect, useRef } from "react";
import { useInRouterContext, useLocation } from "react-router-dom";
import { v4 as uuidv4 } from 'uuid';

const UploadContext = createContext();

const LOCATE_NAV_FAILSAFE_MS = 3000;

function matchesLocateDestination(location, request) {
  if (!location || !request) return false;

  if (request.scope === 'dataroom') {
    if (!request.dataroomId) return false;
    const expectedPath = `/datarooms/${request.dataroomId}`;
    if (location.pathname !== expectedPath) return false;
    const urlFolder = new URLSearchParams(location.search).get('folder') || null;
    return urlFolder === (request.folderId || null);
  }

  const expectedPath = request.folderId
    ? `/documents/folders/${request.folderId}`
    : '/documents';
  return location.pathname === expectedPath;
}

function LocateRouteGuard({ locateRequest, clearLocateRequest }) {
  const location = useLocation();
  const stateRef = useRef({
    nonce: null,
    originKey: null,
    reachedDestination: false,
  });

  useEffect(() => {
    if (!locateRequest) {
      stateRef.current = { nonce: null, originKey: null, reachedDestination: false };
      return undefined;
    }

    const locationKey = `${location.pathname}${location.search}`;
    const isAtDestination = matchesLocateDestination(location, locateRequest);

    if (stateRef.current.nonce !== locateRequest.nonce) {
      stateRef.current = {
        nonce: locateRequest.nonce,
        originKey: locationKey,
        reachedDestination: isAtDestination,
      };
    } else if (isAtDestination) {
      stateRef.current.reachedDestination = true;
    } else if (stateRef.current.reachedDestination || locationKey !== stateRef.current.originKey) {
      // User left the destination or navigated somewhere else instead
      clearLocateRequest(locateRequest.nonce);
      return undefined;
    }

    if (!isAtDestination) {
      const nonce = locateRequest.nonce;
      const timerId = window.setTimeout(() => {
        clearLocateRequest(nonce);
      }, LOCATE_NAV_FAILSAFE_MS);
      return () => window.clearTimeout(timerId);
    }

    return undefined;
  }, [locateRequest, location, clearLocateRequest]);

  return null;
}

export function UploadProvider({ children }) {
  const [uploads, setUploads] = useState({});
  const [locateRequest, setLocateRequest] = useState(null);
  const inRouter = useInRouterContext();

  const isUploading = useMemo(
    () => Object.values(uploads).some((upload) => upload.status === 'uploading'),
    [uploads]
  );

  useEffect(() => {
    const handleBeforeUnload = (event) => {
      if (isUploading) {
        event.preventDefault();
        event.returnValue = ''; // For legacy browsers
      }
    };

    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
    };
  }, [isUploading]);

  const addUploads = useCallback((files, metadata = {}) => {
    const newUploads = {};
    const fileIdMap = new Map();

    Array.from(files).forEach(file => {
      const id = uuidv4();
      newUploads[id] = {
        id,
        file,
        status: 'uploading',
        progress: 0,
        error: null,
        ...metadata,
      };
      fileIdMap.set(file, id);
    });

    setUploads(prev => ({ ...prev, ...newUploads }));
    return fileIdMap;
  }, []);

  const updateUpload = useCallback((id, data) => {
    setUploads(prev => {
      if (!prev[id]) return prev;
      const updatedUploads = { ...prev };
      updatedUploads[id] = { ...updatedUploads[id], ...data };
      return updatedUploads;
    });
  }, []);

  const clearCompleted = useCallback(() => {
    setUploads(prev => {
      const activeUploads = {};
      Object.values(prev).forEach(upload => {
        if (upload.status === 'uploading') {
          activeUploads[upload.id] = upload;
        }
      });
      return activeUploads;
    });
  }, []);

  const requestLocateItem = useCallback(
    ({ id, type = 'document', scope = 'documents', dataroomId = null, folderId = null }) => {
      if (!id) return;
      setLocateRequest({
        id: String(id),
        type,
        scope,
        dataroomId: dataroomId ? String(dataroomId) : null,
        folderId: folderId ? String(folderId) : null,
        nonce: uuidv4(),
      });
    },
    []
  );

  const clearLocateRequest = useCallback((nonce) => {
    setLocateRequest((prev) => {
      if (!prev) return null;
      if (nonce && prev.nonce !== nonce) return prev;
      return null;
    });
  }, []);

  const value = useMemo(() => ({
    uploads,
    addUploads,
    updateUpload,
    clearCompleted,
    locateRequest,
    requestLocateItem,
    clearLocateRequest,
  }), [uploads, addUploads, updateUpload, clearCompleted, locateRequest, requestLocateItem, clearLocateRequest]);

  return (
    <UploadContext.Provider value={value}>
      {inRouter && (
        <LocateRouteGuard
          locateRequest={locateRequest}
          clearLocateRequest={clearLocateRequest}
        />
      )}
      {children}
    </UploadContext.Provider>
  );
}

export function useUpload() {
  const context = useContext(UploadContext);
  if (context === undefined) {
    throw new Error('useUpload must be used within an UploadProvider');
  }
  return context;
}
