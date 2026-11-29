import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig({
  plugins: [tailwindcss()],
  server: { host: "localhost", port: 5173, strictPort: true, proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    outDir: "web-dist",
    target: "esnext",
    minify: "terser",
    rollupOptions: {
      onwarn(warning, warn) {
        if (warning.code !== "MODULE_LEVEL_DIRECTIVE") warn(warning);
      },
    },
  },
});
