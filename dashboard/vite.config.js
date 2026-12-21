import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

function proxyError(proxy) {
  proxy.on("error", (_err, _req, res) => {
    if (res.writableEnded) return;
    res.writeHead(503, { "Content-Type": "application/json" });
    res.end(JSON.stringify({
      error: "The GuardOps API is not running on port 8000. Start uvicorn, then try again.",
    }));
  });
}

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true, configure: proxyError },
      "/health": { target: "http://127.0.0.1:8000", changeOrigin: true, configure: proxyError },
    },
  },
});
