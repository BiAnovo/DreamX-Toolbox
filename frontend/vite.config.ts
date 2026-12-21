import { fileURLToPath, URL } from "node:url";

import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

export default defineConfig(() => {
  const apiTarget = process.env.VITE_API_TARGET ?? "http://127.0.0.1:8765";
  return {
    base: "/ui/",
    plugins: [vue()],
    resolve: {
      alias: [
        { find: /^@\/api\/(.*)$/, replacement: fileURLToPath(new URL("./src/modules/deliver/api/$1", import.meta.url)) },
        { find: /^@\/components\/(.*)$/, replacement: fileURLToPath(new URL("./src/modules/deliver/components/$1", import.meta.url)) },
        { find: /^@\/composables\/(.*)$/, replacement: fileURLToPath(new URL("./src/modules/deliver/composables/$1", import.meta.url)) },
        { find: /^@\/domain\/(.*)$/, replacement: fileURLToPath(new URL("./src/modules/deliver/domain/$1", import.meta.url)) },
        { find: /^@\/stores\/(.*)$/, replacement: fileURLToPath(new URL("./src/modules/deliver/stores/$1", import.meta.url)) },
        { find: "@", replacement: fileURLToPath(new URL("./src", import.meta.url)) },
      ],
    },
    build: {
      outDir: fileURLToPath(new URL("../backend/src/resolve_multiversion/web", import.meta.url)),
      emptyOutDir: true,
      sourcemap: false,
      target: "es2022",
    },
    server: {
      host: "127.0.0.1",
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": {
          target: apiTarget,
          changeOrigin: false,
        },
      },
    },
  };
});
