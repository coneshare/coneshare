/// <reference types="vitest" />
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PDFJS_ASSET_SUBDIRS = ["wasm", "cmaps", "standard_fonts"];
const PDFJS_MIME_TYPES = {
  ".wasm": "application/wasm",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".bcmap": "application/octet-stream",
  ".pfb": "application/octet-stream",
  ".ttf": "application/octet-stream",
  ".otf": "application/octet-stream",
};

// Recursively copy static assets with explicit 0755/0644 permissions instead of
// fs.cpSync, which can produce non-readable (0200) files across Docker/macOS
// VirtioFS bind mounts and cause 403 errors when served by Nginx.
function copyDirReadable(srcDir, destDir) {
  fs.mkdirSync(destDir, { recursive: true, mode: 0o755 });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    const srcPath = path.join(srcDir, entry.name);
    const destPath = path.join(destDir, entry.name);
    if (entry.isDirectory()) {
      copyDirReadable(srcPath, destPath);
    } else if (entry.isFile()) {
      fs.copyFileSync(srcPath, destPath);
      fs.chmodSync(destPath, 0o644);
    }
  }
}

/**
 * Expose pdfjs-dist runtime assets (wasm, cmaps, standard_fonts) at /pdfjs/...
 * in both `vite dev` and `vite build` without committing binaries to git.
 *
 * Background: pdfjs-dist v6+ moved CCITTFax/JBIG2 (jbig2.wasm), JPEG2000
 * (openjpeg.wasm), and color management (qcms_bg.wasm) out of pdf.worker.mjs
 * into external WASM/fallback files loaded via `wasmUrl` (paired with `cMapUrl`
 * and `standardFontDataUrl` in src/hooks/usePdfDocument.js). Without these
 * assets, scanned PDFs using CCITTFax/JBIG2 silently render as blank pages and
 * non-embedded CJK/standard fonts fail to display.
 */
function pdfjsAssetsPlugin() {
  const pdfjsRoot = path.resolve(__dirname, "node_modules/pdfjs-dist");

  return {
    name: "coneshare-pdfjs-assets",
    configureServer(server) {
      server.middlewares.use("/pdfjs", (req, res, next) => {
        const rawUrl = (req.url || "").split("?")[0];
        let decodedPath;
        try {
          decodedPath = decodeURIComponent(rawUrl);
        } catch {
          next();
          return;
        }
        const trimmed = decodedPath.replace(/^\/+/, "");
        const slashIdx = trimmed.indexOf("/");
        if (slashIdx <= 0) {
          next();
          return;
        }
        const subdir = trimmed.slice(0, slashIdx);
        const relFile = trimmed.slice(slashIdx + 1);
        if (!PDFJS_ASSET_SUBDIRS.includes(subdir) || !relFile) {
          next();
          return;
        }

        const subdirRoot = path.resolve(pdfjsRoot, subdir);
        const filePath = path.resolve(subdirRoot, relFile);
        if (!filePath.startsWith(subdirRoot + path.sep)) {
          res.statusCode = 403;
          res.end("Forbidden");
          return;
        }

        try {
          if (!fs.statSync(filePath).isFile()) {
            next();
            return;
          }
        } catch {
          next();
          return;
        }

        const ext = path.extname(filePath).toLowerCase();
        res.setHeader("Content-Type", PDFJS_MIME_TYPES[ext] || "application/octet-stream");
        res.statusCode = 200;
        fs.createReadStream(filePath).pipe(res);
      });
    },
    writeBundle(outputOptions) {
      const outDir = outputOptions.dir || path.resolve(__dirname, "dist");
      for (const subdir of PDFJS_ASSET_SUBDIRS) {
        const srcDir = path.join(pdfjsRoot, subdir);
        if (fs.existsSync(srcDir)) {
          copyDirReadable(srcDir, path.join(outDir, "pdfjs", subdir));
        }
      }
    },
  };
}

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react(), pdfjsAssetsPlugin()],
  build: {
    rollupOptions: {
      output: {
        // Vendor & shared chunking strategy: isolate heavy libraries and group shared primitives for optimal caching and on-demand loading
        manualChunks(id) {
          if (id.includes('node_modules')) {
            // React runtime and routing core (global app baseline, long-term cacheable)
            if (id.includes('node_modules/react') || id.includes('node_modules/react-dom') || id.includes('node_modules/react-router')) {
              return 'vendor-react';
            }
            // HLS.js video streaming library (~500KB+, dynamically loaded on video preview)
            if (id.includes('node_modules/hls.js')) {
              return 'vendor-hls';
            }
            // PDF.js rendering engine (~400KB+, dynamically loaded on PDF preview)
            if (id.includes('node_modules/pdfjs-dist')) {
              return 'vendor-pdfjs';
            }
            // Drag-and-drop utilities (only loaded on admin / reordering pages)
            if (id.includes('node_modules/@dnd-kit')) {
              return 'vendor-dndkit';
            }
            // Lucide icons (consolidated to avoid generating dozens of sub-1KB icon chunks)
            if (id.includes('node_modules/lucide-react')) {
              return 'vendor-icons';
            }
            // Radix UI primitives (consolidate common modals, popovers, and dropdown menus)
            if (id.includes('node_modules/@radix-ui')) {
              return 'vendor-ui';
            }
          }
          // Shared internal UI primitives (Input, Label, Badge, FileTypeIcon, etc.)
          // Grouping into a dedicated chunk prevents Rollup from fragmenting small components or accidentally merging them into admin routes
          if (id.includes('/src/components/ui/') || id.includes('/src/components/documents/FileTypeIcon') || id.includes('/src/components/common/LanguagePicker')) {
            return 'shared-ui';
          }
        },
      },
    },
  },
  server: {
    proxy: {
      '/api': {
        target: 'http://backend:8000',
        changeOrigin: true,
      },
      '/.well-known/oauth-authorization-server': {
        target: 'http://backend:8000',
        changeOrigin: true,
      },
      '/.well-known/oauth-protected-resource': {
        target: 'http://mcp_server:8001',
        changeOrigin: true,
      },
      '/mcp': {
        target: 'http://mcp_server:8001',
        changeOrigin: true,
      },
      '/media': {
        target: 'http://backend:8000',
        changeOrigin: true,
      },
      '/files': {
        target: 'http://core:8080',
        changeOrigin: true,
      },      
    },
  },  
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: "./src/tests/setup.js",
    include: ["src/tests/**/*.test.{js,jsx}", ],
  },
});
