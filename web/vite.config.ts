import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";

/** FNV-1a over the emitted file names, which carry their content hashes. */
function hash(text: string): string {
  let value = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) value = Math.imul(value ^ text.charCodeAt(i), 0x01000193);
  return (value >>> 0).toString(16).padStart(8, "0");
}

/** The server reads this meta tag for the health answer. */
const buildId: Plugin = {
  name: "build-id",
  transformIndexHtml: {
    order: "post",
    handler: (_html, { bundle }) => [
      {
        tag: "meta",
        attrs: { name: "build-id", content: bundle ? hash(Object.keys(bundle).sort().join()) : "dev" },
        injectTo: "head",
      },
    ],
  },
};

export default defineConfig(({ mode }) => ({
  base: "/",
  plugins: [react(), buildId],
  server: {
    // The logic modules shared with the old UI live in ../ui until the release.
    fs: { allow: [".."] },
    proxy: { "/api": loadEnv(mode, ".", "MCM_").MCM_API_URL || "http://127.0.0.1:8000" },
  },
}));
