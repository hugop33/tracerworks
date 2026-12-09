import path from "node:path";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// THE FACTORY'S WEB APP (spec tracerworks-dev#123): built by `self-update` in
// the installed copy (`npm ci`, then `vite build`) and served by `serve`
// under `/app/` — hence `base`, every asset's address under it.
//
// THE KIT, copied as is into `vendor/supabase` (`vendor/supabase/VENDOR.md`)
// and imported by the names its own code and documentation use: `ui`,
// `ui-patterns/<module>`, `icons`, `common`. Its packages import each other
// by those names too, so the aliases are global — and exact (`^ui$`), so a
// path that merely starts with `ui` is never caught.
const KIT = path.resolve(import.meta.dirname, "./vendor/supabase/packages");

export default defineConfig({
  base: "/app/",
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: [
      { find: "@", replacement: path.resolve(import.meta.dirname, "./src") },
      { find: /^ui$/, replacement: `${KIT}/ui/index.tsx` },
      { find: /^ui-patterns\/(.*)$/, replacement: `${KIT}/ui-patterns/src/$1` },
      { find: /^icons$/, replacement: `${KIT}/icons/src/icons/index.ts` },
      { find: /^common$/, replacement: `${KIT}/common/index.tsx` },
    ],
    dedupe: ["react", "react-dom", "radix-ui"],
  },
  build: {
    // Read by `serve` (`/app/`) and by `self-update`, which builds it.
    outDir: "dist",
    chunkSizeWarningLimit: 1500,
  },
  test: {
    // The pure functions and the templates, rendered: a DOM of its own.
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
    // Two processes at most (03/12): the VPS shares its memory with the
    // full suites of the CI runners — five forks of ~300 MB each took it down
    // to 175 MB free while two runners worked, and the workshop stopped answering.
    maxWorkers: 2,
  },
});
