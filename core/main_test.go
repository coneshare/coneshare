package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
)

func TestHandleDownloadSanitizesFilename(t *testing.T) {
	// Create a temporary storage directory
	tempDir, err := os.MkdirTemp("", "coneshare-test-storage")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	// Write a dummy file to download
	storageKey := "uploads/test-file.txt"
	fullPath := filepath.Join(tempDir, storageKey)
	err = os.MkdirAll(filepath.Dir(fullPath), 0755)
	if err != nil {
		t.Fatalf("failed to create storage dir structure: %v", err)
	}
	err = os.WriteFile(fullPath, []byte("hello world"), 0644)
	if err != nil {
		t.Fatalf("failed to write dummy file: %v", err)
	}

	config := Config{
		StoragePath: tempDir,
	}

	// Insert a token with a malicious filename containing path traversal
	token := "test-token"
	tokenStore[token] = TokenInfo{
		Action:     tokenActionDownload,
		StorageKey: storageKey,
		Filename:   "../../etc/evil.txt",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}

	// Set up router and recorder
	r := chi.NewRouter()
	r.Get("/files/download/{token}", handleDownload(config, tokenActionDownload, "attachment"))

	req := httptest.NewRequest("GET", "/files/download/test-token", nil)
	w := httptest.NewRecorder()

	r.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Errorf("expected status 200, got %d", w.Code)
	}

	contentDisposition := w.Header().Get("Content-Disposition")
	expectedHeader := `attachment; filename*=UTF-8''evil.txt`
	if contentDisposition != expectedHeader {
		t.Errorf("expected Content-Disposition %q, got %q", expectedHeader, contentDisposition)
	}
}

func TestHandleDownloadBlocksPathTraversalOutsideStorageRoot(t *testing.T) {
	// Create a parent directory containing storage and a secret file outside storage
	baseDir, err := os.MkdirTemp("", "coneshare-test-base")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(baseDir)

	storageDir := filepath.Join(baseDir, "storage")
	err = os.MkdirAll(storageDir, 0755)
	if err != nil {
		t.Fatalf("failed to create storage dir: %v", err)
	}

	secretFile := filepath.Join(baseDir, "secret.txt")
	err = os.WriteFile(secretFile, []byte("super-secret-django-key"), 0644)
	if err != nil {
		t.Fatalf("failed to write secret file: %v", err)
	}

	config := Config{
		StoragePath: storageDir,
	}

	traversalKeys := []string{
		"../secret.txt",
		"../../secret.txt",
		"uploads/../../secret.txt",
	}

	for i, key := range traversalKeys {
		dlToken := "traversal-dl-token-" + string(rune('a'+i))
		prevToken := "traversal-prev-token-" + string(rune('a'+i))
		storeLock.Lock()
		tokenStore[dlToken] = TokenInfo{
			Action:     tokenActionDownload,
			StorageKey: key,
			ExpiresAt:  time.Now().Add(1 * time.Hour),
		}
		tokenStore[prevToken] = TokenInfo{
			Action:     tokenActionPreview,
			StorageKey: key,
			ExpiresAt:  time.Now().Add(1 * time.Hour),
		}
		storeLock.Unlock()

		r := chi.NewRouter()
		r.Get("/files/download/{token}", handleDownload(config, tokenActionDownload, "attachment"))
		r.Get("/files/preview/{token}", handleDownload(config, tokenActionPreview, "inline"))
		r.Get("/files/preview/{token}/*", handleDownload(config, tokenActionPreview, "inline"))

		// Test /files/download/{token}
		req := httptest.NewRequest("GET", "/files/download/"+dlToken, nil)
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		if w.Code != http.StatusForbidden {
			t.Errorf("key %q: expected status 403 Forbidden on download, got %d", key, w.Code)
		}

		// Test /files/preview/{token}
		reqPreview := httptest.NewRequest("GET", "/files/preview/"+prevToken, nil)
		wPreview := httptest.NewRecorder()
		r.ServeHTTP(wPreview, reqPreview)
		if wPreview.Code != http.StatusForbidden {
			t.Errorf("key %q: expected status 403 Forbidden on preview, got %d", key, wPreview.Code)
		}
	}
}

func TestGenerateURLHandlerRejectsPathTraversal(t *testing.T) {
	handler := generateURLHandler("download", 1*time.Hour)

	invalidKeys := []string{
		"../secret.txt",
		"/etc/passwd",
		"uploads/../../secret.txt",
	}

	for _, key := range invalidKeys {
		body := `{"storage_key":"` + key + `"}`
		req := httptest.NewRequest("POST", "/internal/v1/generate-download-url", strings.NewReader(body))
		w := httptest.NewRecorder()
		handler(w, req)

		if w.Code != http.StatusBadRequest {
			t.Errorf("key %q: expected status 400 Bad Request on generate-url, got %d", key, w.Code)
		}
	}
}

func TestGetFileInfoHandler(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-fileinfo")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	storageKey := "org123/sub/sample.pdf"
	fullPath := filepath.Join(tempDir, storageKey)
	err = os.MkdirAll(filepath.Dir(fullPath), 0755)
	if err != nil {
		t.Fatalf("failed to create dirs: %v", err)
	}
	content := []byte("this is a sample 35-byte file content")
	err = os.WriteFile(fullPath, content, 0644)
	if err != nil {
		t.Fatalf("failed to write test file: %v", err)
	}

	config := Config{
		StoragePath: tempDir,
	}
	handler := getFileInfoHandler(config)

	// 1. Existing file test
	body := `{"storage_key":"` + storageKey + `"}`
	req := httptest.NewRequest("POST", "/internal/v1/file-info", strings.NewReader(body))
	w := httptest.NewRecorder()
	handler(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 OK, got %d", w.Code)
	}
	expectedJSON := `{"exists":true,"size":37}`
	trimmedBody := strings.TrimSpace(w.Body.String())
	if trimmedBody != expectedJSON {
		t.Errorf("expected %s, got %s", expectedJSON, trimmedBody)
	}

	// 2. Non-existent file test
	missingBody := `{"storage_key":"org123/missing.pdf"}`
	reqMissing := httptest.NewRequest("POST", "/internal/v1/file-info", strings.NewReader(missingBody))
	wMissing := httptest.NewRecorder()
	handler(wMissing, reqMissing)

	if wMissing.Code != http.StatusOK {
		t.Fatalf("expected 200 OK for missing file, got %d", wMissing.Code)
	}
	expectedMissingJSON := `{"exists":false,"size":0}`
	if strings.TrimSpace(wMissing.Body.String()) != expectedMissingJSON {
		t.Errorf("expected %s, got %s", expectedMissingJSON, strings.TrimSpace(wMissing.Body.String()))
	}

	// 3. Relative path boundary test
	traversalBody := `{"storage_key":"../../etc/passwd"}`
	reqTraversal := httptest.NewRequest("POST", "/internal/v1/file-info", strings.NewReader(traversalBody))
	wTraversal := httptest.NewRecorder()
	handler(wTraversal, reqTraversal)

	if wTraversal.Code != http.StatusForbidden {
		t.Errorf("expected 403 Forbidden for path outside root, got %d", wTraversal.Code)
	}
}

type failingReader struct {
	data   []byte
	offset int
}

func (r *failingReader) Read(p []byte) (n int, err error) {
	if r.offset < len(r.data) {
		p[0] = r.data[r.offset]
		r.offset++
		return 1, nil
	}
	return 0, errors.New("simulated network connection drop")
}

func TestHandleUploadAtomicRenameAndCleanup(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-upload-atomic")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath: tempDir,
	}

	r := chi.NewRouter()
	r.Put("/files/upload/{token}", handleUpload(config))

	// 1. Successful upload test
	storageKeySuccess := "org123/docs/complete.pdf"
	tokenSuccess := "token-success-atomic"
	storeLock.Lock()
	tokenStore[tokenSuccess] = TokenInfo{
		Action:     tokenActionUpload,
		StorageKey: storageKeySuccess,
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	storeLock.Unlock()

	payload := "complete upload file content payload"
	reqSuccess := httptest.NewRequest("PUT", "/files/upload/"+tokenSuccess, strings.NewReader(payload))
	wSuccess := httptest.NewRecorder()
	r.ServeHTTP(wSuccess, reqSuccess)

	if wSuccess.Code != http.StatusOK {
		t.Fatalf("expected 200 OK, got %d", wSuccess.Code)
	}

	finalPath := filepath.Join(tempDir, storageKeySuccess)
	data, err := os.ReadFile(finalPath)
	if err != nil {
		t.Fatalf("expected final file to exist: %v", err)
	}
	if string(data) != payload {
		t.Fatalf("expected file content %q, got %q", payload, string(data))
	}

	// Verify no temporary .part- files remain
	entries, err := os.ReadDir(filepath.Dir(finalPath))
	if err != nil {
		t.Fatalf("failed to read storage dir: %v", err)
	}
	for _, entry := range entries {
		if strings.Contains(entry.Name(), ".part-") {
			t.Errorf("expected no leftover .part- files, found: %s", entry.Name())
		}
	}

	// 2. Interrupted/failing upload test
	storageKeyFail := "org123/docs/aborted.pdf"
	tokenFail := "token-fail-atomic"
	storeLock.Lock()
	tokenStore[tokenFail] = TokenInfo{
		Action:     tokenActionUpload,
		StorageKey: storageKeyFail,
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	storeLock.Unlock()

	reqFail := httptest.NewRequest("PUT", "/files/upload/"+tokenFail, &failingReader{data: []byte("partial")})
	wFail := httptest.NewRecorder()
	r.ServeHTTP(wFail, reqFail)

	if wFail.Code != http.StatusInternalServerError {
		t.Fatalf("expected 500 InternalServerError, got %d", wFail.Code)
	}

	// Verify target file was NOT created
	failFinalPath := filepath.Join(tempDir, storageKeyFail)
	if _, err := os.Stat(failFinalPath); !os.IsNotExist(err) {
		t.Fatalf("aborted upload file should not exist at final path")
	}

	// Verify temporary .part- file was cleaned up
	failDirEntries, err := os.ReadDir(filepath.Dir(failFinalPath))
	if err == nil {
		for _, entry := range failDirEntries {
			if strings.Contains(entry.Name(), ".part-") {
				t.Errorf("expected temp part file to be removed on error, found: %s", entry.Name())
			}
		}
	}
}

func TestHandleDownloadSubpathAccessRestrictions(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-subpath")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath: tempDir,
	}

	// 1. Create a regular single file and an adjacent file in the same directory bucket
	regularKey := "org123/a1/regular-doc.pdf"
	adjacentKey := "org123/a1/other-doc.pdf"

	regularPath := filepath.Join(tempDir, regularKey)
	adjacentPath := filepath.Join(tempDir, adjacentKey)

	if err := os.MkdirAll(filepath.Dir(regularPath), 0755); err != nil {
		t.Fatalf("failed to create directory: %v", err)
	}
	if err := os.WriteFile(regularPath, []byte("regular document content"), 0644); err != nil {
		t.Fatalf("failed to write file: %v", err)
	}
	if err := os.WriteFile(adjacentPath, []byte("adjacent document content"), 0644); err != nil {
		t.Fatalf("failed to write file: %v", err)
	}

	// 2. Create an HLS playlist and segment in a dedicated *_hls directory
	hlsPlaylistKey := "org123/a1/video_hls/playlist.m3u8"
	hlsSegmentKey := "org123/a1/video_hls/segment0.ts"

	hlsPlaylistPath := filepath.Join(tempDir, hlsPlaylistKey)
	hlsSegmentPath := filepath.Join(tempDir, hlsSegmentKey)

	if err := os.MkdirAll(filepath.Dir(hlsPlaylistPath), 0755); err != nil {
		t.Fatalf("failed to create hls directory: %v", err)
	}
	if err := os.WriteFile(hlsPlaylistPath, []byte("#EXTM3U\nsegment0.ts"), 0644); err != nil {
		t.Fatalf("failed to write hls playlist: %v", err)
	}
	if err := os.WriteFile(hlsSegmentPath, []byte("hls segment 0 binary data"), 0644); err != nil {
		t.Fatalf("failed to write hls segment: %v", err)
	}

	// 3. Register tokens
	regularToken := "token-regular-file"
	hlsToken := "token-hls-video"

	storeLock.Lock()
	tokenStore[regularToken] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: regularKey,
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	tokenStore[hlsToken] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: hlsPlaylistKey,
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	storeLock.Unlock()

	r := chi.NewRouter()
	r.Get("/files/preview/{token}", handleDownload(config, tokenActionPreview, "inline"))
	r.Get("/files/preview/{token}/*", handleDownload(config, tokenActionPreview, "inline"))

	// Case A: Regular single-file token without subpath -> 200 OK
	reqA := httptest.NewRequest("GET", "/files/preview/"+regularToken, nil)
	wA := httptest.NewRecorder()
	r.ServeHTTP(wA, reqA)
	if wA.Code != http.StatusOK {
		t.Errorf("regular token without subpath: expected 200 OK, got %d", wA.Code)
	}

	// Case B: Regular single-file token with subpath to adjacent file in bucket -> 403 Forbidden
	reqB := httptest.NewRequest("GET", "/files/preview/"+regularToken+"/other-doc.pdf", nil)
	wB := httptest.NewRecorder()
	r.ServeHTTP(wB, reqB)
	if wB.Code != http.StatusForbidden {
		t.Errorf("regular token with subpath to adjacent file: expected 403 Forbidden, got %d", wB.Code)
	}

	// Case C: HLS playlist token without subpath -> 200 OK
	reqC := httptest.NewRequest("GET", "/files/preview/"+hlsToken, nil)
	wC := httptest.NewRecorder()
	r.ServeHTTP(wC, reqC)
	if wC.Code != http.StatusOK {
		t.Errorf("hls token without subpath: expected 200 OK, got %d", wC.Code)
	}

	// Case D: HLS playlist token with valid segment subpath -> 200 OK
	reqD := httptest.NewRequest("GET", "/files/preview/"+hlsToken+"/segment0.ts", nil)
	wD := httptest.NewRecorder()
	r.ServeHTTP(wD, reqD)
	if wD.Code != http.StatusOK {
		t.Errorf("hls token with segment subpath: expected 200 OK, got %d", wD.Code)
	}

	// Case E: HLS playlist token with subpath traversal escaping hls directory -> 403 Forbidden
	reqE := httptest.NewRequest("GET", "/files/preview/"+hlsToken+"/../other-doc.pdf", nil)
	wE := httptest.NewRecorder()
	r.ServeHTTP(wE, reqE)
	if wE.Code != http.StatusForbidden {
		t.Errorf("hls token with traversal subpath: expected 403 Forbidden, got %d", wE.Code)
	}
}

func TestHandleDownloadPreviewSecurityHeaders(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-preview")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	testFile := filepath.Join(tempDir, "doc.pdf")
	if err := os.WriteFile(testFile, []byte("%PDF-1.4 test"), 0644); err != nil {
		t.Fatalf("failed to create test file: %v", err)
	}

	config := Config{
		StoragePath: tempDir,
	}

	tokenStore["preview-pdf-token"] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: "doc.pdf",
		Filename:   "doc.pdf",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}

	r := chi.NewRouter()
	r.Get("/files/preview/{token}", handleDownload(config, tokenActionPreview, "inline"))

	req := httptest.NewRequest("GET", "/files/preview/preview-pdf-token", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", w.Code)
	}

	if csp := w.Header().Get("Content-Security-Policy"); csp != "default-src 'none'; sandbox" {
		t.Errorf("expected CSP 'default-src 'none'; sandbox', got %q", csp)
	}
	if nosniff := w.Header().Get("X-Content-Type-Options"); nosniff != "nosniff" {
		t.Errorf("expected nosniff, got %q", nosniff)
	}
	if cd := w.Header().Get("Content-Disposition"); cd != "inline; filename*=UTF-8''doc.pdf" {
		t.Errorf("expected inline disposition, got %q", cd)
	}
}

func TestHandleDownloadForcesAttachmentForDangerousExtensions(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-dangerous-preview")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath: tempDir,
	}

	dangerousFiles := []struct {
		filename string
		content  string
	}{
		{"page.html", "<html><script>console.log(1)</script></html>"},
		{"sample.htm", "<html><body>test</body></html>"},
		{"vector.svg", "<svg><circle cx='5' cy='5' r='4'/></svg>"},
		{"script.js", "console.log('hi');"},
	}

	r := chi.NewRouter()
	r.Get("/files/preview/{token}", handleDownload(config, tokenActionPreview, "inline"))

	for i, df := range dangerousFiles {
		filePath := filepath.Join(tempDir, df.filename)
		if err := os.WriteFile(filePath, []byte(df.content), 0644); err != nil {
			t.Fatalf("failed to write %s: %v", df.filename, err)
		}

		token := fmt.Sprintf("dangerous-token-%d", i)
		tokenStore[token] = TokenInfo{
			Action:     tokenActionPreview,
			StorageKey: df.filename,
			Filename:   df.filename,
			ExpiresAt:  time.Now().Add(1 * time.Hour),
		}

		req := httptest.NewRequest("GET", "/files/preview/"+token, nil)
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)

		if w.Code != http.StatusOK {
			t.Fatalf("file %s: expected status 200, got %d", df.filename, w.Code)
		}

		expectedCD := fmt.Sprintf("attachment; filename*=UTF-8''%s", df.filename)
		if cd := w.Header().Get("Content-Disposition"); cd != expectedCD {
			t.Errorf("file %s: expected Content-Disposition %q, got %q", df.filename, expectedCD, cd)
		}
		if nosniff := w.Header().Get("X-Content-Type-Options"); nosniff != "nosniff" {
			t.Errorf("file %s: expected nosniff, got %q", df.filename, nosniff)
		}
	}

	// Test diverging filename and storage key extension:
	// Filename claims .png but physical file on disk is .html -> must still force attachment
	divergingToken := "diverging-name-token"
	tokenStore[divergingToken] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: "page.html",
		Filename:   "photo.png",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	reqDiverging := httptest.NewRequest("GET", "/files/preview/"+divergingToken, nil)
	wDiverging := httptest.NewRecorder()
	r.ServeHTTP(wDiverging, reqDiverging)
	if wDiverging.Code != http.StatusOK {
		t.Fatalf("diverging token: expected status 200, got %d", wDiverging.Code)
	}
	expectedDivergingCD := "attachment; filename*=UTF-8''photo.png"
	if cd := wDiverging.Header().Get("Content-Disposition"); cd != expectedDivergingCD {
		t.Errorf("diverging token: expected Content-Disposition %q, got %q", expectedDivergingCD, cd)
	}

	// Filename is dangerous but stored file on disk has a benign extension -> must still force attachment
	if err := os.WriteFile(filepath.Join(tempDir, "payload.bin"), []byte("<html><body>content</body></html>"), 0644); err != nil {
		t.Fatalf("failed to write payload.bin: %v", err)
	}
	benignKeyToken := "dangerous-filename-benign-key-token"
	tokenStore[benignKeyToken] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: "payload.bin",
		Filename:   "page.html",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	reqBenign := httptest.NewRequest("GET", "/files/preview/"+benignKeyToken, nil)
	wBenign := httptest.NewRecorder()
	r.ServeHTTP(wBenign, reqBenign)
	if wBenign.Code != http.StatusOK {
		t.Fatalf("benign key token: expected status 200, got %d", wBenign.Code)
	}
	expectedBenignCD := "attachment; filename*=UTF-8''page.html"
	if cd := wBenign.Header().Get("Content-Disposition"); cd != expectedBenignCD {
		t.Errorf("benign key token: expected Content-Disposition %q, got %q", expectedBenignCD, cd)
	}
}

func TestHealthHandler(t *testing.T) {
	req := httptest.NewRequest("GET", "/health", nil)
	w := httptest.NewRecorder()
	handler := healthHandler()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", w.Code)
	}

	var res map[string]string
	if err := json.Unmarshal(w.Body.Bytes(), &res); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}

	if res["status"] != "ok" {
		t.Errorf("expected status 'ok', got %q", res["status"])
	}
}

func TestGeneratePreviewURLExpiryDuration(t *testing.T) {
	handler := generateURLHandler("preview", 5*time.Minute)

	// 1. Regular file without custom expiry -> 5 minutes
	reqBody1 := URLRequest{StorageKey: "docs/sample.pdf"}
	body1, _ := json.Marshal(reqBody1)
	req1 := httptest.NewRequest("POST", "/internal/v1/generate-preview-url", strings.NewReader(string(body1)))
	w1 := httptest.NewRecorder()
	handler.ServeHTTP(w1, req1)
	if w1.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w1.Code)
	}
	var res1 URLResponse
	json.Unmarshal(w1.Body.Bytes(), &res1)
	token1 := strings.TrimPrefix(res1.URL, "/files/preview/")
	storeLock.RLock()
	info1 := tokenStore[token1]
	storeLock.RUnlock()
	d1 := time.Until(info1.ExpiresAt)
	if d1 < 4*time.Minute || d1 > 6*time.Minute {
		t.Errorf("expected ~5m expiry for regular file, got %v", d1)
	}

	// 2. Video HLS playlist without custom expiry -> defaults to 4 hours
	reqBody2 := URLRequest{StorageKey: "videos/vid_hls/playlist.m3u8"}
	body2, _ := json.Marshal(reqBody2)
	req2 := httptest.NewRequest("POST", "/internal/v1/generate-preview-url", strings.NewReader(string(body2)))
	w2 := httptest.NewRecorder()
	handler.ServeHTTP(w2, req2)
	if w2.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w2.Code)
	}
	var res2 URLResponse
	json.Unmarshal(w2.Body.Bytes(), &res2)
	token2 := strings.TrimPrefix(res2.URL, "/files/preview/")
	storeLock.RLock()
	info2 := tokenStore[token2]
	storeLock.RUnlock()
	d2 := time.Until(info2.ExpiresAt)
	if d2 < 3*time.Hour+50*time.Minute || d2 > 4*time.Hour+10*time.Minute {
		t.Errorf("expected ~4h expiry for HLS video stream, got %v", d2)
	}

	// 3. Custom expiry_seconds provided (e.g. 2 hours = 7200s)
	reqBody3 := URLRequest{StorageKey: "docs/sample.pdf", ExpirySeconds: 7200}
	body3, _ := json.Marshal(reqBody3)
	req3 := httptest.NewRequest("POST", "/internal/v1/generate-preview-url", strings.NewReader(string(body3)))
	w3 := httptest.NewRecorder()
	handler.ServeHTTP(w3, req3)
	if w3.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w3.Code)
	}
	var res3 URLResponse
	json.Unmarshal(w3.Body.Bytes(), &res3)
	token3 := strings.TrimPrefix(res3.URL, "/files/preview/")
	storeLock.RLock()
	info3 := tokenStore[token3]
	storeLock.RUnlock()
	d3 := time.Until(info3.ExpiresAt)
	if d3 < 1*time.Hour+50*time.Minute || d3 > 2*time.Hour+10*time.Minute {
		t.Errorf("expected ~2h custom expiry, got %v", d3)
	}

	// 4. Custom expiry exceeding 24 hours -> capped at 24 hours
	reqBody4 := URLRequest{StorageKey: "docs/sample.pdf", ExpirySeconds: 100000} // > 27 hours
	body4, _ := json.Marshal(reqBody4)
	req4 := httptest.NewRequest("POST", "/internal/v1/generate-preview-url", strings.NewReader(string(body4)))
	w4 := httptest.NewRecorder()
	handler.ServeHTTP(w4, req4)
	if w4.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w4.Code)
	}
	var res4 URLResponse
	json.Unmarshal(w4.Body.Bytes(), &res4)
	token4 := strings.TrimPrefix(res4.URL, "/files/preview/")
	storeLock.RLock()
	info4 := tokenStore[token4]
	storeLock.RUnlock()
	d4 := time.Until(info4.ExpiresAt)
	if d4 < 23*time.Hour+50*time.Minute || d4 > 24*time.Hour+time.Second {
		t.Errorf("expected capped at ~24h, got %v", d4)
	}

	// 5. Huge ExpirySeconds that would overflow int64 if multiplied by time.Second (10 billion seconds)
	body5, _ := json.Marshal(URLRequest{StorageKey: "org1/doc.pdf", ExpirySeconds: 10000000000})
	req5 := httptest.NewRequest("POST", "/internal/v1/generate-preview-url", strings.NewReader(string(body5)))
	w5 := httptest.NewRecorder()
	handler.ServeHTTP(w5, req5)
	if w5.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w5.Code)
	}
	var res5 URLResponse
	json.Unmarshal(w5.Body.Bytes(), &res5)
	token5 := strings.TrimPrefix(res5.URL, "/files/preview/")
	storeLock.RLock()
	info5 := tokenStore[token5]
	storeLock.RUnlock()
	d5 := time.Until(info5.ExpiresAt)
	if d5 < 23*time.Hour+50*time.Minute || d5 > 24*time.Hour+time.Second {
		t.Errorf("expected huge value capped at ~24h without overflow, got %v", d5)
	}
}

func TestDeleteFileHandler_HLSFolderRecursively(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-delete-hls")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath: tempDir,
	}

	// 1. Create HLS folder with m3u8 playlist and .ts segments
	hlsKey := "org1/videos/demo_hls"
	hlsDir := filepath.Join(tempDir, hlsKey)
	if err := os.MkdirAll(hlsDir, 0755); err != nil {
		t.Fatalf("failed to create hls dir: %v", err)
	}
	if err := os.WriteFile(filepath.Join(hlsDir, "playlist.m3u8"), []byte("#EXTM3U"), 0644); err != nil {
		t.Fatalf("failed to write m3u8: %v", err)
	}
	if err := os.WriteFile(filepath.Join(hlsDir, "segment0.ts"), []byte("video data"), 0644); err != nil {
		t.Fatalf("failed to write ts: %v", err)
	}

	handler := deleteFileHandler(config)

	// Call delete-file on the HLS directory
	body, _ := json.Marshal(URLRequest{StorageKey: hlsKey})
	req := httptest.NewRequest("POST", "/delete-file", strings.NewReader(string(body)))
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusNoContent {
		t.Fatalf("expected 204 No Content, got %d (body: %s)", w.Code, w.Body.String())
	}

	// Verify the entire HLS directory and its contents are gone
	if _, err := os.Stat(hlsDir); !os.IsNotExist(err) {
		t.Fatalf("expected hls dir %s to be deleted, but it still exists", hlsDir)
	}
}

func TestHandleDownloadAndPreviewHeadMethod(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-head")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath:      tempDir,
		InternalAPIToken: "test-secret",
	}

	storageKey := "org/files/doc.pdf"
	fullPath := filepath.Join(tempDir, storageKey)
	if err := os.MkdirAll(filepath.Dir(fullPath), 0755); err != nil {
		t.Fatalf("failed to create dir: %v", err)
	}
	content := []byte("pdf document content for head method check")
	if err := os.WriteFile(fullPath, content, 0644); err != nil {
		t.Fatalf("failed to write test file: %v", err)
	}

	downloadToken := "head-download-token"
	previewToken := "head-preview-token"
	storeLock.Lock()
	tokenStore[downloadToken] = TokenInfo{
		Action:     tokenActionDownload,
		StorageKey: storageKey,
		Filename:   "doc.pdf",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	tokenStore[previewToken] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: storageKey,
		Filename:   "doc.pdf",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	storeLock.Unlock()

	router := setupRouter(config)

	// 1. HEAD request for download
	reqDownload := httptest.NewRequest(http.MethodHead, "/files/download/"+downloadToken, nil)
	wDownload := httptest.NewRecorder()
	router.ServeHTTP(wDownload, reqDownload)

	if wDownload.Code != http.StatusOK {
		t.Fatalf("expected HEAD /files/download to return 200 OK, got %d", wDownload.Code)
	}
	if wDownload.Body.Len() != 0 {
		t.Fatalf("expected HEAD response body to be empty, got %d bytes", wDownload.Body.Len())
	}
	if length := wDownload.Header().Get("Content-Length"); length != fmt.Sprintf("%d", len(content)) {
		t.Errorf("expected Content-Length %d, got %s", len(content), length)
	}
	if ranges := wDownload.Header().Get("Accept-Ranges"); ranges != "bytes" {
		t.Errorf("expected Accept-Ranges: bytes, got %s", ranges)
	}
	if disp := wDownload.Header().Get("Content-Disposition"); !strings.HasPrefix(disp, "attachment;") {
		t.Errorf("expected attachment Content-Disposition, got %s", disp)
	}

	// 2. HEAD request for preview
	reqPreview := httptest.NewRequest(http.MethodHead, "/files/preview/"+previewToken, nil)
	wPreview := httptest.NewRecorder()
	router.ServeHTTP(wPreview, reqPreview)

	if wPreview.Code != http.StatusOK {
		t.Fatalf("expected HEAD /files/preview to return 200 OK, got %d", wPreview.Code)
	}
	if wPreview.Body.Len() != 0 {
		t.Fatalf("expected HEAD response body to be empty, got %d bytes", wPreview.Body.Len())
	}
	if disp := wPreview.Header().Get("Content-Disposition"); !strings.HasPrefix(disp, "inline;") {
		t.Errorf("expected inline Content-Disposition, got %s", disp)
	}

	// 3. HEAD request for HLS wildcard subpath
	hlsDirKey := "org/videos/movie_hls/playlist.m3u8"
	hlsFullPath := filepath.Join(tempDir, hlsDirKey)
	segmentPath := filepath.Join(tempDir, "org/videos/movie_hls/segment_001.ts")
	if err := os.MkdirAll(filepath.Dir(hlsFullPath), 0755); err != nil {
		t.Fatalf("failed to create hls dir: %v", err)
	}
	if err := os.WriteFile(hlsFullPath, []byte("#EXTM3U\n#EXT-X-STREAM-INF\n"), 0644); err != nil {
		t.Fatalf("failed to write playlist: %v", err)
	}
	segmentContent := []byte("ts segment data 123456789")
	if err := os.WriteFile(segmentPath, segmentContent, 0644); err != nil {
		t.Fatalf("failed to write segment: %v", err)
	}

	hlsToken := "head-hls-token"
	storeLock.Lock()
	tokenStore[hlsToken] = TokenInfo{
		Action:     tokenActionPreview,
		StorageKey: hlsDirKey,
		Filename:   "playlist.m3u8",
		ExpiresAt:  time.Now().Add(1 * time.Hour),
	}
	storeLock.Unlock()

	reqHLS := httptest.NewRequest(http.MethodHead, "/files/preview/"+hlsToken+"/segment_001.ts", nil)
	wHLS := httptest.NewRecorder()
	router.ServeHTTP(wHLS, reqHLS)

	if wHLS.Code != http.StatusOK {
		t.Fatalf("expected HEAD /files/preview/* to return 200 OK, got %d", wHLS.Code)
	}
	if wHLS.Body.Len() != 0 {
		t.Fatalf("expected HEAD HLS response body to be empty, got %d bytes", wHLS.Body.Len())
	}
	if length := wHLS.Header().Get("Content-Length"); length != fmt.Sprintf("%d", len(segmentContent)) {
		t.Errorf("expected Content-Length %d, got %s", len(segmentContent), length)
	}
}

func TestCopyFileHandlerAtomicAndCleanup(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-copy")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath:      tempDir,
		InternalAPIToken: "secret-token",
	}

	sourceKey := "org/source/document.pdf"
	destKey := "org/dest/document_copy.pdf"
	sourceFullPath := filepath.Join(tempDir, sourceKey)
	destFullPath := filepath.Join(tempDir, destKey)

	if err := os.MkdirAll(filepath.Dir(sourceFullPath), 0755); err != nil {
		t.Fatalf("failed to create source dir: %v", err)
	}
	content := []byte("source file content for atomic copy test")
	if err := os.WriteFile(sourceFullPath, content, 0644); err != nil {
		t.Fatalf("failed to write source file: %v", err)
	}

	router := setupRouter(config)

	// 1. Successful copy
	reqBody := CopyFileRequest{
		SourceStorageKey:      sourceKey,
		DestinationStorageKey: destKey,
	}
	bodyBytes, _ := json.Marshal(reqBody)
	req := httptest.NewRequest(http.MethodPost, "/internal/v1/copy-file", strings.NewReader(string(bodyBytes)))
	req.Header.Set("Authorization", "Bearer secret-token")
	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201 Created, got %d: %s", w.Code, w.Body.String())
	}

	destData, err := os.ReadFile(destFullPath)
	if err != nil {
		t.Fatalf("failed to read copied destination file: %v", err)
	}
	if string(destData) != string(content) {
		t.Fatalf("copied content mismatch: got %q, expected %q", string(destData), string(content))
	}

	// Verify no temporary .part- files remain
	destEntries, err := os.ReadDir(filepath.Dir(destFullPath))
	if err != nil {
		t.Fatalf("failed to read destination dir: %v", err)
	}
	for _, entry := range destEntries {
		if strings.Contains(entry.Name(), ".part-") {
			t.Errorf("expected no leftover .part- files, found: %s", entry.Name())
		}
	}

	// 2. Source file not found
	reqBodyNotFound := CopyFileRequest{
		SourceStorageKey:      "org/missing/file.pdf",
		DestinationStorageKey: "org/dest/another.pdf",
	}
	notFoundBytes, _ := json.Marshal(reqBodyNotFound)
	reqNotFound := httptest.NewRequest(http.MethodPost, "/internal/v1/copy-file", strings.NewReader(string(notFoundBytes)))
	reqNotFound.Header.Set("Authorization", "Bearer secret-token")
	wNotFound := httptest.NewRecorder()
	router.ServeHTTP(wNotFound, reqNotFound)

	if wNotFound.Code != http.StatusNotFound {
		t.Fatalf("expected 404 NotFound, got %d", wNotFound.Code)
	}
}

func TestDeletePagesDirectoryRecursively(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-pages-delete")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath: tempDir,
	}
	handler := deleteFileHandler(config)

	// 1. Non-empty *_pages directory is removed recursively
	pagesKey := "org1/a1/b2/doc_pages"
	pagesDir := filepath.Join(tempDir, pagesKey)
	if err := os.MkdirAll(pagesDir, 0755); err != nil {
		t.Fatalf("failed to create pages dir: %v", err)
	}
	for _, name := range []string{"page_1.jpg", "page_2.jpg"} {
		if err := os.WriteFile(filepath.Join(pagesDir, name), []byte("jpeg data"), 0644); err != nil {
			t.Fatalf("failed to write %s: %v", name, err)
		}
	}

	body, _ := json.Marshal(URLRequest{StorageKey: pagesKey})
	req := httptest.NewRequest(http.MethodPost, "/delete-file", strings.NewReader(string(body)))
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusNoContent {
		t.Fatalf("expected 204 No Content, got %d (body: %s)", w.Code, w.Body.String())
	}
	if _, err := os.Stat(pagesDir); !os.IsNotExist(err) {
		t.Fatalf("expected pages dir %s to be deleted, but it still exists", pagesDir)
	}

	// 2. Non-empty regular directory (neither *_hls nor *_pages) is not recursively removed
	regularKey := "org1/a1/b2/regular_dir"
	regularDir := filepath.Join(tempDir, regularKey)
	if err := os.MkdirAll(regularDir, 0755); err != nil {
		t.Fatalf("failed to create regular dir: %v", err)
	}
	regularFile := filepath.Join(regularDir, "file.txt")
	if err := os.WriteFile(regularFile, []byte("keep me"), 0644); err != nil {
		t.Fatalf("failed to write regular file: %v", err)
	}

	regBody, _ := json.Marshal(URLRequest{StorageKey: regularKey})
	regReq := httptest.NewRequest(http.MethodPost, "/delete-file", strings.NewReader(string(regBody)))
	regW := httptest.NewRecorder()
	handler.ServeHTTP(regW, regReq)

	if regW.Code != http.StatusInternalServerError {
		t.Fatalf("expected 500 when attempting to delete non-empty regular dir, got %d", regW.Code)
	}
	if _, err := os.Stat(regularFile); err != nil {
		t.Fatalf("expected regular file %s to remain intact, got err: %v", regularFile, err)
	}
}

func TestTwoLevelAndLegacyStorageKeyUploadDownloadCopy(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-sharded-keys")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath:      tempDir,
		InternalAPIToken: "secret-token",
	}
	router := setupRouter(config)

	for _, tc := range []struct {
		name string
		key  string
		body string
	}{
		{name: "two-level-sharded", key: "org1/a1/b2/c3d4e5f678901234567890123456.pdf", body: "two-level content"},
		{name: "legacy-one-level", key: "org1/a1/b2c3d4e5f678901234567890123456.pdf", body: "legacy content"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			// Generate upload URL
			reqBody, _ := json.Marshal(URLRequest{StorageKey: tc.key})
			genReq := httptest.NewRequest(http.MethodPost, "/internal/v1/generate-upload-url", strings.NewReader(string(reqBody)))
			genReq.Header.Set("Authorization", "Bearer secret-token")
			genW := httptest.NewRecorder()
			router.ServeHTTP(genW, genReq)
			if genW.Code != http.StatusOK {
				t.Fatalf("generate upload url failed: %d %s", genW.Code, genW.Body.String())
			}
			var uploadResp URLResponse
			if err := json.Unmarshal(genW.Body.Bytes(), &uploadResp); err != nil {
				t.Fatalf("failed to decode upload url response: %v", err)
			}

			// Upload file
			putReq := httptest.NewRequest(http.MethodPut, uploadResp.URL, strings.NewReader(tc.body))
			putW := httptest.NewRecorder()
			router.ServeHTTP(putW, putReq)
			if putW.Code != http.StatusOK {
				t.Fatalf("upload failed: %d %s", putW.Code, putW.Body.String())
			}

			// Generate download URL & fetch
			dlGenReq := httptest.NewRequest(http.MethodPost, "/internal/v1/generate-download-url", strings.NewReader(string(reqBody)))
			dlGenReq.Header.Set("Authorization", "Bearer secret-token")
			dlGenW := httptest.NewRecorder()
			router.ServeHTTP(dlGenW, dlGenReq)
			if dlGenW.Code != http.StatusOK {
				t.Fatalf("generate download url failed: %d", dlGenW.Code)
			}
			var dlResp URLResponse
			if err := json.Unmarshal(dlGenW.Body.Bytes(), &dlResp); err != nil {
				t.Fatalf("failed to decode download url response: %v", err)
			}

			getReq := httptest.NewRequest(http.MethodGet, dlResp.URL, nil)
			getW := httptest.NewRecorder()
			router.ServeHTTP(getW, getReq)
			if getW.Code != http.StatusOK || getW.Body.String() != tc.body {
				t.Fatalf("download mismatch: status=%d body=%q", getW.Code, getW.Body.String())
			}

			// Copy from legacy/new key to a new two-level key
			destKey := "org1/ff/ee/copy_" + tc.name + ".pdf"
			copyBody, _ := json.Marshal(CopyFileRequest{
				SourceStorageKey:      tc.key,
				DestinationStorageKey: destKey,
			})
			copyReq := httptest.NewRequest(http.MethodPost, "/internal/v1/copy-file", strings.NewReader(string(copyBody)))
			copyReq.Header.Set("Authorization", "Bearer secret-token")
			copyW := httptest.NewRecorder()
			router.ServeHTTP(copyW, copyReq)
			if copyW.Code != http.StatusCreated {
				t.Fatalf("copy failed: %d %s", copyW.Code, copyW.Body.String())
			}
			copiedBytes, err := os.ReadFile(filepath.Join(tempDir, destKey))
			if err != nil || string(copiedBytes) != tc.body {
				t.Fatalf("copied file mismatch: err=%v body=%q", err, string(copiedBytes))
			}
		})
	}
}

func TestHandleUploadEnforcesMaxUploadSize(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-max-upload")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath:        tempDir,
		InternalAPIToken:   "secret-token",
		MaxUploadSizeBytes: 10,
	}
	router := setupRouter(config)

	requestUploadURL := func(storageKey string, maxSizeBytes int64) string {
		reqBody, _ := json.Marshal(URLRequest{
			StorageKey:   storageKey,
			MaxSizeBytes: maxSizeBytes,
		})
		genReq := httptest.NewRequest(http.MethodPost, "/internal/v1/generate-upload-url", strings.NewReader(string(reqBody)))
		genReq.Header.Set("Authorization", "Bearer secret-token")
		genW := httptest.NewRecorder()
		router.ServeHTTP(genW, genReq)
		if genW.Code != http.StatusOK {
			t.Fatalf("generate upload url failed: %d %s", genW.Code, genW.Body.String())
		}
		var resp URLResponse
		if err := json.Unmarshal(genW.Body.Bytes(), &resp); err != nil {
			t.Fatalf("failed to decode upload url response: %v", err)
		}
		return resp.URL
	}

	assertNoLeftovers := func(storageKey string) {
		targetPath := filepath.Join(tempDir, storageKey)
		if _, err := os.Stat(targetPath); !os.IsNotExist(err) {
			t.Fatalf("expected target file %s not to exist after rejected upload", targetPath)
		}
		matches, _ := filepath.Glob(targetPath + ".part-*")
		if len(matches) != 0 {
			t.Fatalf("expected no temp .part-* files for %s, found %v", storageKey, matches)
		}
	}

	t.Run("rejects known Content-Length exceeding global cap", func(t *testing.T) {
		key := "org1/aa/bb/too_large_known.bin"
		uploadURL := requestUploadURL(key, 0)
		putReq := httptest.NewRequest(http.MethodPut, uploadURL, strings.NewReader("0123456789X"))
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusRequestEntityTooLarge {
			t.Fatalf("expected 413 Request Entity Too Large, got %d (%s)", putW.Code, putW.Body.String())
		}
		assertNoLeftovers(key)
	})

	t.Run("rejects streamed body with unknown Content-Length exceeding global cap", func(t *testing.T) {
		key := "org1/aa/bb/too_large_chunked.bin"
		uploadURL := requestUploadURL(key, 0)
		putReq := httptest.NewRequest(http.MethodPut, uploadURL, strings.NewReader("0123456789X"))
		putReq.ContentLength = -1
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusRequestEntityTooLarge {
			t.Fatalf("expected 413 Request Entity Too Large, got %d (%s)", putW.Code, putW.Body.String())
		}
		assertNoLeftovers(key)
	})

	t.Run("per-token max_size_bytes tightens limit below global cap", func(t *testing.T) {
		key := "org1/aa/bb/token_limit.bin"
		uploadURL := requestUploadURL(key, 5)
		putReq := httptest.NewRequest(http.MethodPut, uploadURL, strings.NewReader("123456"))
		putReq.ContentLength = -1
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusRequestEntityTooLarge {
			t.Fatalf("expected 413 for per-token limit, got %d (%s)", putW.Code, putW.Body.String())
		}
		assertNoLeftovers(key)
	})

	t.Run("per-token max_size_bytes cannot exceed global cap", func(t *testing.T) {
		key := "org1/aa/bb/token_above_global.bin"
		uploadURL := requestUploadURL(key, 100)
		putReq := httptest.NewRequest(http.MethodPut, uploadURL, strings.NewReader("0123456789X"))
		putReq.ContentLength = -1
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusRequestEntityTooLarge {
			t.Fatalf("expected 413 when exceeding global cap, got %d (%s)", putW.Code, putW.Body.String())
		}
		assertNoLeftovers(key)
	})

	t.Run("allows upload within effective limit", func(t *testing.T) {
		key := "org1/aa/bb/within_limit.bin"
		uploadURL := requestUploadURL(key, 5)
		putReq := httptest.NewRequest(http.MethodPut, uploadURL, strings.NewReader("12345"))
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusOK {
			t.Fatalf("expected 200 OK, got %d (%s)", putW.Code, putW.Body.String())
		}
		got, err := os.ReadFile(filepath.Join(tempDir, key))
		if err != nil || string(got) != "12345" {
			t.Fatalf("unexpected saved content: err=%v body=%q", err, string(got))
		}
	})
}

func TestLoadConfigParsesMaxUploadSizeMB(t *testing.T) {
	t.Setenv("MAX_UPLOAD_SIZE_MB", "256")
	cfg := loadConfig()
	if cfg.MaxUploadSizeBytes != 256*1024*1024 {
		t.Fatalf("expected 256 MiB, got %d", cfg.MaxUploadSizeBytes)
	}

	t.Setenv("MAX_UPLOAD_SIZE_MB", "invalid")
	cfg = loadConfig()
	if cfg.MaxUploadSizeBytes != defaultMaxUploadSizeBytes {
		t.Fatalf("expected default %d on invalid env, got %d", defaultMaxUploadSizeBytes, cfg.MaxUploadSizeBytes)
	}

	t.Setenv("MAX_UPLOAD_SIZE_MB", "0")
	cfg = loadConfig()
	if cfg.MaxUploadSizeBytes != defaultMaxUploadSizeBytes {
		t.Fatalf("expected default %d on zero env, got %d", defaultMaxUploadSizeBytes, cfg.MaxUploadSizeBytes)
	}

	t.Setenv("MAX_UPLOAD_SIZE_MB", "9223372036854775807")
	cfg = loadConfig()
	if cfg.MaxUploadSizeBytes != defaultMaxUploadSizeBytes {
		t.Fatalf("expected default %d on overflow env, got %d", defaultMaxUploadSizeBytes, cfg.MaxUploadSizeBytes)
	}
}

func TestTokenActionIsolation(t *testing.T) {
	tempDir, err := os.MkdirTemp("", "coneshare-test-token-action")
	if err != nil {
		t.Fatalf("failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tempDir)

	config := Config{
		StoragePath:        tempDir,
		InternalAPIToken:   "secret-token",
		MaxUploadSizeBytes: 1024 * 1024,
	}
	router := setupRouter(config)

	existingKey := "org1/docs/signed.pdf"
	existingPath := filepath.Join(tempDir, existingKey)
	if err := os.MkdirAll(filepath.Dir(existingPath), 0755); err != nil {
		t.Fatalf("failed to create dir: %v", err)
	}
	originalBytes := []byte("%PDF-1.7\noriginal-immutable-content\n%%EOF\n")
	if err := os.WriteFile(existingPath, originalBytes, 0644); err != nil {
		t.Fatalf("failed to write original file: %v", err)
	}

	issueToken := func(endpoint string, storageKey string, filename string) string {
		t.Helper()
		body, _ := json.Marshal(URLRequest{
			StorageKey: storageKey,
			Filename:   filename,
		})
		req := httptest.NewRequest(http.MethodPost, endpoint, strings.NewReader(string(body)))
		req.Header.Set("Authorization", "Bearer secret-token")
		w := httptest.NewRecorder()
		router.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("%s failed: %d %s", endpoint, w.Code, w.Body.String())
		}
		var resp URLResponse
		if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
			t.Fatalf("failed to decode url response: %v", err)
		}
		parts := strings.Split(strings.TrimPrefix(resp.URL, "/"), "/")
		return parts[len(parts)-1]
	}

	t.Run("download token cannot upload or preview and remains valid for download", func(t *testing.T) {
		dlToken := issueToken("/internal/v1/generate-download-url", existingKey, "signed.pdf")

		// Reject PUT /files/upload/{token}
		putReq := httptest.NewRequest(http.MethodPut, "/files/upload/"+dlToken, strings.NewReader("replaced-bytes"))
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusForbidden {
			t.Fatalf("expected 403 when using download token on upload, got %d", putW.Code)
		}

		// File on disk must remain unmodified
		gotBytes, err := os.ReadFile(existingPath)
		if err != nil || string(gotBytes) != string(originalBytes) {
			t.Fatalf("file on disk was modified: err=%v content=%q", err, string(gotBytes))
		}

		// Reject GET and HEAD /files/preview/{token}
		for _, method := range []string{http.MethodGet, http.MethodHead} {
			prevReq := httptest.NewRequest(method, "/files/preview/"+dlToken, nil)
			prevW := httptest.NewRecorder()
			router.ServeHTTP(prevW, prevReq)
			if prevW.Code != http.StatusForbidden {
				t.Fatalf("expected 403 when using download token on %s preview, got %d", method, prevW.Code)
			}
		}

		// Token must still work on its intended download endpoint
		getReq := httptest.NewRequest(http.MethodGet, "/files/download/"+dlToken, nil)
		getW := httptest.NewRecorder()
		router.ServeHTTP(getW, getReq)
		if getW.Code != http.StatusOK {
			t.Fatalf("expected download token to remain valid after rejected upload, got %d", getW.Code)
		}
		if getW.Body.String() != string(originalBytes) {
			t.Fatalf("unexpected download body: %q", getW.Body.String())
		}
	})

	t.Run("preview token cannot upload or download and remains valid for preview", func(t *testing.T) {
		prevToken := issueToken("/internal/v1/generate-preview-url", existingKey, "signed.pdf")

		putReq := httptest.NewRequest(http.MethodPut, "/files/upload/"+prevToken, strings.NewReader("replaced-bytes"))
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusForbidden {
			t.Fatalf("expected 403 when using preview token on upload, got %d", putW.Code)
		}

		gotBytes, err := os.ReadFile(existingPath)
		if err != nil || string(gotBytes) != string(originalBytes) {
			t.Fatalf("file on disk was modified: err=%v content=%q", err, string(gotBytes))
		}

		for _, method := range []string{http.MethodGet, http.MethodHead} {
			dlReq := httptest.NewRequest(method, "/files/download/"+prevToken, nil)
			dlW := httptest.NewRecorder()
			router.ServeHTTP(dlW, dlReq)
			if dlW.Code != http.StatusForbidden {
				t.Fatalf("expected 403 when using preview token on %s download, got %d", method, dlW.Code)
			}
		}

		getReq := httptest.NewRequest(http.MethodGet, "/files/preview/"+prevToken, nil)
		getW := httptest.NewRecorder()
		router.ServeHTTP(getW, getReq)
		if getW.Code != http.StatusOK {
			t.Fatalf("expected preview token to remain valid after rejected upload, got %d", getW.Code)
		}
	})

	t.Run("upload token cannot download or preview and remains usable for upload", func(t *testing.T) {
		newKey := "org1/docs/new-upload.pdf"
		upToken := issueToken("/internal/v1/generate-upload-url", newKey, "")

		for _, path := range []string{"/files/download/" + upToken, "/files/preview/" + upToken} {
			req := httptest.NewRequest(http.MethodGet, path, nil)
			w := httptest.NewRecorder()
			router.ServeHTTP(w, req)
			if w.Code != http.StatusForbidden {
				t.Fatalf("expected 403 when using upload token on %s, got %d", path, w.Code)
			}
		}

		putReq := httptest.NewRequest(http.MethodPut, "/files/upload/"+upToken, strings.NewReader("fresh-content"))
		putW := httptest.NewRecorder()
		router.ServeHTTP(putW, putReq)
		if putW.Code != http.StatusOK {
			t.Fatalf("expected upload token to succeed on upload, got %d", putW.Code)
		}
		got, err := os.ReadFile(filepath.Join(tempDir, newKey))
		if err != nil || string(got) != "fresh-content" {
			t.Fatalf("unexpected uploaded content: err=%v body=%q", err, string(got))
		}
	})

	t.Run("token without action fails closed across all endpoints", func(t *testing.T) {
		bareToken := "token-missing-action"
		storeLock.Lock()
		tokenStore[bareToken] = TokenInfo{
			StorageKey: existingKey,
			Filename:   "signed.pdf",
			ExpiresAt:  time.Now().Add(1 * time.Hour),
		}
		storeLock.Unlock()
		defer func() {
			storeLock.Lock()
			delete(tokenStore, bareToken)
			storeLock.Unlock()
		}()

		cases := []struct {
			method string
			path   string
		}{
			{http.MethodPut, "/files/upload/" + bareToken},
			{http.MethodGet, "/files/download/" + bareToken},
			{http.MethodGet, "/files/preview/" + bareToken},
		}
		for _, tc := range cases {
			req := httptest.NewRequest(tc.method, tc.path, strings.NewReader("attempt"))
			w := httptest.NewRecorder()
			router.ServeHTTP(w, req)
			if w.Code != http.StatusForbidden {
				t.Fatalf("expected 403 for actionless token on %s %s, got %d", tc.method, tc.path, w.Code)
			}
		}
	})
}
