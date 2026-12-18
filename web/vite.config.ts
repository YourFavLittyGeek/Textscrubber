import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The built app is served by the local FastAPI server from accio/web/static. No CDN, no external resources.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: { outDir: "../accio/web/static", emptyOutDir: true, sourcemap: false, assetsInlineLimit: 0 },
  test: { environment: "jsdom", globals: true },
});
