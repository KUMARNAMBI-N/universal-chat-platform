import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
      "@ubp/shared": path.resolve(__dirname, "../../packages/shared/src/index.ts"),
      "@ubp/api-client": path.resolve(__dirname, "../../packages/api-client/src/index.ts"),
      "@ubp/auth": path.resolve(__dirname, "../../packages/auth/src/index.ts"),
      "@ubp/ui": path.resolve(__dirname, "../../packages/ui/src/index.tsx"),
      "@ubp/form-builder": path.resolve(__dirname, "../../packages/form-builder/src/index.tsx"),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
});
