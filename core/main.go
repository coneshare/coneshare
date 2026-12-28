package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"
	"github.com/google/uuid"
	"github.com/joho/godotenv"
)

const defaultMaxUploadSizeBytes int64 = 4 * 1024 * 1024 * 1024 // 4 GiB

const (
	tokenActionUpload   = "upload"
	tokenActionDownload = "download"
	tokenActionPreview  = "preview"
)

type Config struct {
	StoragePath        string
	InternalAPIToken   string
	ServerPort         string
	MaxUploadSizeBytes int64
}

type URLRequest struct {
	StorageKey    string `json:"storage_key"`
	Filename      string `json:"filename"`
	ExpirySeconds int    `json:"expiry_seconds,omitempty"`
	MaxSizeBytes  int64  `json:"max_size_bytes,omitempty"`
}

type URLResponse struct {
	URL string `json:"url"`
}

type CopyFileRequest struct {
	SourceStorageKey      string `json:"source_storage_key"`
	DestinationStorageKey string `json:"destination_storage_key"`
}

type FileInfoResponse struct {
	Exists bool  `json:"exists"`
	Size   int64 `json:"size"`
}

type TokenInfo struct {
	Action       string
	StorageKey   string
	Filename     string
	ExpiresAt    time.Time
	MaxSizeBytes int64
}

// TODO: The tokenStore is a global in-memory map. This approach has two main drawbacks:
//
//	Scalability: The service is stateful. If you need to run multiple instances for high availability or load balancing, they won't share the token state, causing requests to fail depending on which instance they hit.
//	Testability: Global state makes parallel testing difficult and can lead to flaky tests.
//
// Consider encapsulating the token store and its lock within a struct that can be passed to handlers. For production scalability, might eventually need to move this state to a shared store like Redis.
var (
	tokenStore = make(map[string]TokenInfo)
	storeLock  = sync.RWMutex{}
)

func main() {
	err := godotenv.Load()
	if err != nil {
		log.Println("No .env file found, using environment variables")
	}

	config := loadConfig()

	// Start a background goroutine to clean up expired tokens
	go cleanupExpiredTokens()

	r := setupRouter(config)

	log.Printf("Starting file server on port %s", config.ServerPort)
	if err := http.ListenAndServe(":"+config.ServerPort, r); err != nil {
		log.Fatalf("Failed to start server: %v", err)
	}
}

func setupRouter(config Config) *chi.Mux {
	r := chi.NewRouter()
	r.Use(middleware.Logger)
	r.Use(middleware.Recoverer)

	// Internal API routes, protected by a shared token
	r.Route("/internal/v1", func(r chi.Router) {
		r.Use(AuthMiddleware(config.InternalAPIToken))
		r.Post("/generate-upload-url", generateURLHandler(tokenActionUpload, 1*time.Hour))
		r.Post("/generate-download-url", generateURLHandler(tokenActionDownload, 1*time.Hour))
		r.Post("/generate-preview-url", generateURLHandler(tokenActionPreview, 5*time.Minute))
		r.Post("/delete-file", deleteFileHandler(config))
		r.Post("/copy-file", copyFileHandler(config))
		r.Post("/file-info", getFileInfoHandler(config))
	})

	// Health check endpoint
	r.Get("/health", healthHandler())

	// Public routes for file handling
	r.Put("/files/upload/{token}", handleUpload(config))
	r.Get("/files/download/{token}", handleDownload(config, tokenActionDownload, "attachment"))
	r.Head("/files/download/{token}", handleDownload(config, tokenActionDownload, "attachment"))
	r.Get("/files/preview/{token}", handleDownload(config, tokenActionPreview, "inline"))
	r.Head("/files/preview/{token}", handleDownload(config, tokenActionPreview, "inline"))
	r.Get("/files/preview/{token}/*", handleDownload(config, tokenActionPreview, "inline"))
	r.Head("/files/preview/{token}/*", handleDownload(config, tokenActionPreview, "inline"))

	return r
}

func loadConfig() Config {
	maxUploadBytes := defaultMaxUploadSizeBytes
	if rawMB := strings.TrimSpace(getEnv("MAX_UPLOAD_SIZE_MB", "")); rawMB != "" {
		const maxSafeMB = (1<<63 - 1) / (1024 * 1024)
		if parsedMB, err := strconv.ParseInt(rawMB, 10, 64); err == nil && parsedMB > 0 && parsedMB <= maxSafeMB {
			maxUploadBytes = parsedMB * 1024 * 1024
		} else {
			log.Printf("Invalid MAX_UPLOAD_SIZE_MB=%q, using default %d bytes", rawMB, defaultMaxUploadSizeBytes)
		}
	}
	return Config{
		StoragePath:        getEnv("STORAGE_PATH", "/storage"),
		InternalAPIToken:   getEnv("INTERNAL_API_TOKEN", ""),
		ServerPort:         getEnv("PORT", "8080"),
		MaxUploadSizeBytes: maxUploadBytes,
	}
}

func generateURLHandler(action string, expiryDuration time.Duration) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var reqBody URLRequest
		if err := json.NewDecoder(r.Body).Decode(&reqBody); err != nil {
			http.Error(w, "Invalid request body", http.StatusBadRequest)
			return
		}
		if reqBody.StorageKey == "" {
			http.Error(w, "storage_key is required", http.StatusBadRequest)
			return
		}

		cleanKey := filepath.Clean(reqBody.StorageKey)
		if strings.HasPrefix(cleanKey, "..") || filepath.IsAbs(reqBody.StorageKey) {
			http.Error(w, "Invalid storage_key", http.StatusBadRequest)
			return
		}

		tokenExpiry := expiryDuration
		if reqBody.ExpirySeconds > 0 {
			maxDuration := 24 * time.Hour
			maxSeconds := int(maxDuration / time.Second)
			if reqBody.ExpirySeconds > maxSeconds {
				tokenExpiry = maxDuration
			} else {
				tokenExpiry = time.Duration(reqBody.ExpirySeconds) * time.Second
			}
		} else if action == tokenActionPreview && (strings.HasSuffix(cleanKey, "playlist.m3u8") || strings.Contains(cleanKey, "_hls")) {
			// Video HLS streams require longer TTL to support playback beyond 5 minutes
			tokenExpiry = 4 * time.Hour
		}

		token := uuid.New().String()
		expiry := time.Now().Add(tokenExpiry)

		var maxSizeBytes int64
		if action == tokenActionUpload && reqBody.MaxSizeBytes > 0 {
			maxSizeBytes = reqBody.MaxSizeBytes
		}

		storeLock.Lock()
		tokenStore[token] = TokenInfo{
			Action:       action,
			StorageKey:   reqBody.StorageKey,
			Filename:     reqBody.Filename,
			ExpiresAt:    expiry,
			MaxSizeBytes: maxSizeBytes,
		}
		storeLock.Unlock()

		url := filepath.Join("/files", action, token)
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(URLResponse{URL: url})
	}
}

func handleUpload(config Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		token := chi.URLParam(r, "token")

		storeLock.Lock()
		info, ok := tokenStore[token]
		now := time.Now()
		validUploadToken := ok && info.Action == tokenActionUpload && !now.After(info.ExpiresAt)
		if validUploadToken {
			delete(tokenStore, token) // Token is single-use
		} else if ok && now.After(info.ExpiresAt) {
			delete(tokenStore, token)
		}
		storeLock.Unlock()

		if !validUploadToken {
			http.Error(w, "Invalid or expired upload token", http.StatusForbidden)
			return
		}

		filePath := filepath.Join(config.StoragePath, info.StorageKey)

		// Security check to prevent path traversal.
		storageRoot, err := filepath.Abs(config.StoragePath)
		if err != nil {
			log.Printf("Configuration error: invalid storage path: %v", err)
			http.Error(w, "Internal server error due to server configuration", http.StatusInternalServerError)
			return
		}
		safePrefix := storageRoot + string(os.PathSeparator)

		cleanPath, err := filepath.Abs(filePath)
		if err != nil {
			http.Error(w, "Internal server error", http.StatusInternalServerError)
			return
		}
		if !strings.HasPrefix(cleanPath, safePrefix) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		maxBytes := config.MaxUploadSizeBytes
		if maxBytes <= 0 {
			maxBytes = defaultMaxUploadSizeBytes
		}
		if info.MaxSizeBytes > 0 && info.MaxSizeBytes < maxBytes {
			maxBytes = info.MaxSizeBytes
		}

		if r.ContentLength > maxBytes {
			http.Error(w, "File size exceeds maximum upload limit", http.StatusRequestEntityTooLarge)
			return
		}

		dir := filepath.Dir(filePath)
		if err := os.MkdirAll(dir, 0755); err != nil {
			log.Printf("Error creating directory %s: %v", dir, err)
			http.Error(w, "Could not create storage directory", http.StatusInternalServerError)
			return
		}

		tmpPath := fmt.Sprintf("%s.part-%s", filePath, uuid.New().String())
		outFile, err := os.Create(tmpPath)
		if err != nil {
			log.Printf("Error creating temp file %s: %v", tmpPath, err)
			http.Error(w, "Could not save file", http.StatusInternalServerError)
			return
		}

		uploadSuccess := false
		defer func() {
			outFile.Close()
			if !uploadSuccess {
				os.Remove(tmpPath)
			}
		}()

		limitedBody := http.MaxBytesReader(w, r.Body, maxBytes)
		_, err = io.Copy(outFile, limitedBody)
		if err != nil {
			var maxBytesErr *http.MaxBytesError
			if errors.As(err, &maxBytesErr) {
				http.Error(w, "File size exceeds maximum upload limit", http.StatusRequestEntityTooLarge)
				return
			}
			log.Printf("Error writing file %s: %v", tmpPath, err)
			http.Error(w, "Failed to write file content", http.StatusInternalServerError)
			return
		}

		if err := outFile.Close(); err != nil {
			log.Printf("Error closing temp file %s: %v", tmpPath, err)
			http.Error(w, "Failed to flush file", http.StatusInternalServerError)
			return
		}

		if err := os.Rename(tmpPath, filePath); err != nil {
			log.Printf("Error renaming file from %s to %s: %v", tmpPath, filePath, err)
			http.Error(w, "Failed to finalize file", http.StatusInternalServerError)
			return
		}
		uploadSuccess = true

		w.WriteHeader(http.StatusOK)
	}
}

func deleteFileHandler(config Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var reqBody URLRequest
		if err := json.NewDecoder(r.Body).Decode(&reqBody); err != nil {
			http.Error(w, "Invalid request body", http.StatusBadRequest)
			return
		}
		if reqBody.StorageKey == "" {
			http.Error(w, "storage_key is required", http.StatusBadRequest)
			return
		}

		filePath := filepath.Join(config.StoragePath, reqBody.StorageKey)

		// Security check to prevent path traversal.
		storageRoot, err := filepath.Abs(config.StoragePath)
		if err != nil {
			log.Printf("Configuration error: invalid storage path: %v", err)
			http.Error(w, "Internal server error due to server configuration", http.StatusInternalServerError)
			return
		}
		safePrefix := storageRoot + string(os.PathSeparator)

		cleanPath, err := filepath.Abs(filePath)
		if err != nil {
			http.Error(w, "Internal server error", http.StatusInternalServerError)
			return
		}
		if !strings.HasPrefix(cleanPath, safePrefix) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		fileInfo, err := os.Stat(cleanPath)
		if err != nil {
			if os.IsNotExist(err) {
				// Not an error if file is already gone
				w.WriteHeader(http.StatusNoContent)
				return
			}
			log.Printf("Error stating file %s: %v", cleanPath, err)
			http.Error(w, "Could not delete file", http.StatusInternalServerError)
			return
		}

		if fileInfo.IsDir() {
			baseName := filepath.Base(cleanPath)
			if strings.HasSuffix(baseName, "_hls") || strings.HasSuffix(baseName, "_pages") {
				err = os.RemoveAll(cleanPath)
			} else {
				err = os.Remove(cleanPath)
			}
		} else {
			err = os.Remove(cleanPath)
		}

		if err != nil {
			if os.IsNotExist(err) {
				// Not an error if file is already gone
				w.WriteHeader(http.StatusNoContent)
				return
			}
			log.Printf("Error deleting file %s: %v", cleanPath, err)
			http.Error(w, "Could not delete file", http.StatusInternalServerError)
			return
		}

		w.WriteHeader(http.StatusNoContent)
	}
}

func getFileInfoHandler(config Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var reqBody URLRequest
		if err := json.NewDecoder(r.Body).Decode(&reqBody); err != nil {
			http.Error(w, "Invalid request body", http.StatusBadRequest)
			return
		}
		if reqBody.StorageKey == "" {
			http.Error(w, "storage_key is required", http.StatusBadRequest)
			return
		}

		filePath := filepath.Join(config.StoragePath, reqBody.StorageKey)

		// Security check to prevent path traversal.
		storageRoot, err := filepath.Abs(config.StoragePath)
		if err != nil {
			log.Printf("Configuration error: invalid storage path: %v", err)
			http.Error(w, "Internal server error due to server configuration", http.StatusInternalServerError)
			return
		}
		safePrefix := storageRoot + string(os.PathSeparator)

		cleanPath, err := filepath.Abs(filePath)
		if err != nil {
			http.Error(w, "Internal server error", http.StatusInternalServerError)
			return
		}
		if !strings.HasPrefix(cleanPath, safePrefix) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		w.Header().Set("Content-Type", "application/json")
		info, err := os.Stat(cleanPath)
		if err != nil {
			if os.IsNotExist(err) {
				json.NewEncoder(w).Encode(FileInfoResponse{Exists: false, Size: 0})
				return
			}
			log.Printf("Error checking file info for %s: %v", cleanPath, err)
			http.Error(w, "Could not check file info", http.StatusInternalServerError)
			return
		}

		if info.IsDir() {
			json.NewEncoder(w).Encode(FileInfoResponse{Exists: false, Size: 0})
			return
		}

		json.NewEncoder(w).Encode(FileInfoResponse{
			Exists: true,
			Size:   info.Size(),
		})
	}
}

func copyFileHandler(config Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var reqBody CopyFileRequest
		if err := json.NewDecoder(r.Body).Decode(&reqBody); err != nil {
			http.Error(w, "Invalid request body", http.StatusBadRequest)
			return
		}
		if reqBody.SourceStorageKey == "" || reqBody.DestinationStorageKey == "" {
			http.Error(w, "source_storage_key and destination_storage_key are required", http.StatusBadRequest)
			return
		}

		sourcePath := filepath.Join(config.StoragePath, reqBody.SourceStorageKey)
		destPath := filepath.Join(config.StoragePath, reqBody.DestinationStorageKey)

		// Security check to prevent path traversal.
		storageRoot, err := filepath.Abs(config.StoragePath)
		if err != nil {
			log.Printf("Configuration error: invalid storage path: %v", err)
			http.Error(w, "Internal server error due to server configuration", http.StatusInternalServerError)
			return
		}
		safePrefix := storageRoot + string(os.PathSeparator)

		cleanSourcePath, err := filepath.Abs(sourcePath)
		if err != nil {
			http.Error(w, "Internal server error", http.StatusInternalServerError)
			return
		}
		cleanDestPath, err := filepath.Abs(destPath)
		if err != nil {
			http.Error(w, "Internal server error", http.StatusInternalServerError)
			return
		}
		if !strings.HasPrefix(cleanSourcePath, safePrefix) || !strings.HasPrefix(cleanDestPath, safePrefix) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		sourceFile, err := os.Open(sourcePath)
		if err != nil {
			if os.IsNotExist(err) {
				http.Error(w, "Source file not found", http.StatusNotFound)
				return
			}
			log.Printf("Error opening source file %s: %v", sourcePath, err)
			http.Error(w, "Could not open source file", http.StatusInternalServerError)
			return
		}
		defer sourceFile.Close()

		destDir := filepath.Dir(destPath)
		if err := os.MkdirAll(destDir, 0755); err != nil {
			log.Printf("Error creating destination directory %s: %v", destDir, err)
			http.Error(w, "Could not create storage directory", http.StatusInternalServerError)
			return
		}

		tmpPath := fmt.Sprintf("%s.part-%s", destPath, uuid.New().String())
		destFile, err := os.Create(tmpPath)
		if err != nil {
			log.Printf("Error creating temp file %s: %v", tmpPath, err)
			http.Error(w, "Could not create destination file", http.StatusInternalServerError)
			return
		}

		copySuccess := false
		defer func() {
			destFile.Close()
			if !copySuccess {
				os.Remove(tmpPath)
			}
		}()

		_, err = io.Copy(destFile, sourceFile)
		if err != nil {
			log.Printf("Error copying file from %s to %s: %v", sourcePath, tmpPath, err)
			http.Error(w, "Failed to copy file content", http.StatusInternalServerError)
			return
		}

		if err := destFile.Close(); err != nil {
			log.Printf("Error closing temp file %s: %v", tmpPath, err)
			http.Error(w, "Failed to flush file", http.StatusInternalServerError)
			return
		}

		if err := os.Rename(tmpPath, destPath); err != nil {
			log.Printf("Error renaming file from %s to %s: %v", tmpPath, destPath, err)
			http.Error(w, "Failed to finalize destination file", http.StatusInternalServerError)
			return
		}
		copySuccess = true

		w.WriteHeader(http.StatusCreated)
	}
}

var dangerousInlineExtensions = map[string]bool{
	".html":  true,
	".htm":   true,
	".xhtml": true,
	".svg":   true,
	".xml":   true,
	".js":    true,
	".mjs":   true,
	".php":   true,
	".sh":    true,
}

func handleDownload(config Config, expectedAction string, disposition string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		token := chi.URLParam(r, "token")

		storeLock.RLock()
		info, ok := tokenStore[token]
		storeLock.RUnlock()

		if !ok || expectedAction == "" || info.Action != expectedAction || time.Now().After(info.ExpiresAt) {
			http.Error(w, "Invalid or expired download link", http.StatusForbidden)
			return
		}

		cleanKey := filepath.Clean(info.StorageKey)
		if strings.HasPrefix(cleanKey, "..") || filepath.IsAbs(info.StorageKey) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		subpath := chi.URLParam(r, "*")
		var filePath string
		if subpath != "" {
			// Subpath access is only permitted for HLS playlists located in dedicated *_hls directories.
			// The playlist.m3u8 convention is enforced by generate_video_stream_task in tasks.py.
			parentDir := filepath.Base(filepath.Dir(cleanKey))
			fileName := filepath.Base(cleanKey)
			if fileName != "playlist.m3u8" || !strings.HasSuffix(parentDir, "_hls") {
				http.Error(w, "Forbidden: subpath access not permitted for this token", http.StatusForbidden)
				return
			}

			dir := filepath.Dir(cleanKey)
			filePath = filepath.Join(config.StoragePath, dir, subpath)
		} else {
			filePath = filepath.Join(config.StoragePath, cleanKey)
		}

		// Security check 1: prevent path traversal outside of the storage root.
		storageRoot, err := filepath.Abs(config.StoragePath)
		if err != nil {
			log.Printf("Configuration error: invalid storage path: %v", err)
			http.Error(w, "Internal server error due to server configuration", http.StatusInternalServerError)
			return
		}
		safeRootPrefix := storageRoot + string(os.PathSeparator)

		cleanPath, err := filepath.Abs(filePath)
		if err != nil {
			http.Error(w, "Internal server error", http.StatusInternalServerError)
			return
		}
		if !strings.HasPrefix(cleanPath, safeRootPrefix) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		// Security check 2: prevent path traversal outside of the authorized directory.
		authorizedDir := filepath.Join(config.StoragePath, filepath.Dir(info.StorageKey))
		authorizedDirAbs, err := filepath.Abs(authorizedDir)
		if err != nil {
			log.Printf("Configuration error: invalid storage path: %v", err)
			http.Error(w, "Internal server error due to server configuration", http.StatusInternalServerError)
			return
		}
		safeAuthorizedPrefix := authorizedDirAbs + string(os.PathSeparator)
		if !strings.HasPrefix(cleanPath, safeAuthorizedPrefix) {
			http.Error(w, "Forbidden: path traversal attempt", http.StatusForbidden)
			return
		}

		var downloadName string
		if info.Filename != "" {
			downloadName = filepath.Base(info.Filename)
		} else {
			downloadName = filepath.Base(filePath)
		}

		downloadExt := strings.ToLower(filepath.Ext(downloadName))
		fileExt := strings.ToLower(filepath.Ext(filePath))

		effectiveDisposition := disposition
		if effectiveDisposition == "inline" && (dangerousInlineExtensions[downloadExt] || dangerousInlineExtensions[fileExt]) {
			effectiveDisposition = "attachment"
		}

		w.Header().Set("X-Content-Type-Options", "nosniff")
		if effectiveDisposition == "inline" {
			w.Header().Set("Content-Security-Policy", "default-src 'none'; sandbox")
		}

		safeName := url.PathEscape(downloadName)
		w.Header().Set("Content-Disposition",
			fmt.Sprintf(`%s; filename*=UTF-8''%s`, effectiveDisposition, safeName))
		http.ServeFile(w, r, filePath)
	}
}

func cleanupExpiredTokens() {
	ticker := time.NewTicker(10 * time.Minute)
	defer ticker.Stop()

	for range ticker.C {
		storeLock.Lock()
		for token, info := range tokenStore {
			if time.Now().After(info.ExpiresAt) {
				delete(tokenStore, token)
			}
		}
		storeLock.Unlock()
	}
}

func AuthMiddleware(token string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if token == "" {
				log.Println("Critical: INTERNAL_API_TOKEN is not set. Auth is required and is being enforced.")
				http.Error(w, "Forbidden", http.StatusForbidden)
				return
			}
			authHeader := r.Header.Get("Authorization")
			if authHeader != "Bearer "+token {
				http.Error(w, "Forbidden", http.StatusForbidden)
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

func healthHandler() http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	}
}

func getEnv(key, fallback string) string {
	if value, ok := os.LookupEnv(key); ok {
		return value
	}
	return fallback
}
