# Supabase's UI kit, copied as it is

The dashboard's design system is [Supabase](https://github.com/supabase/supabase)'s
own UI kit, **copied without rewriting** and pinned at one commit. It is imported,
not imitated.

| | |
|---|---|
| Repository | [`supabase/supabase`](https://github.com/supabase/supabase) |
| Commit | `ce807926835fd4550844f0d704229730c41f8d29` (2026-11-25) |
| Paths | `packages/ui`, `packages/ui-patterns`, `packages/config`, `packages/icons`, `packages/tsconfig`, `apps/studio/styles/globals.css`, `LICENSE`; from `packages/common`, what the charts import (`framework.tsx`, `helpers.ts`, its `index.tsx` and its `package.json`) |

## Licences

- The repository is under **Apache-2.0**: its [`LICENSE`](LICENSE) is copied with the rest.
- `packages/ui`, `packages/ui-patterns`, `packages/config` and `packages/common` declare
  **MIT** in their `package.json`; `packages/icons` and `packages/tsconfig` declare none
  and fall under the repository's Apache-2.0.
- No file is relicensed or stripped of its notices. The copy is intact, except for the
  patches below, each one a readable diff.

## How the app uses it

- `ui`, `ui-patterns/<module>`, `icons` and `common` resolve to this copy (aliases in
  `web/vite.config.ts`, `paths` in `web/tsconfig.json`), as in Supabase's own code.
- `web/tsconfig.kit.json` type-checks the kit with its monorepo's settings
  (`packages/tsconfig`) and builds its declarations, which the app reads.
- `web/src/kit/kit.css` imports Studio's global stylesheet, compiled by Tailwind, with
  its dark theme everywhere. The app's own departures live in one sheet,
  `web/src/kit/ecarts.css`, loaded after it: the accent blue, the terminal-like
  surfaces and texts, one monospace font.

## The patches

Every departure from the copy is a diff in `patches/`. There is no other.

| File | Diff | Why |
|---|---|---|
| `apps/studio/styles/globals.css` | `patches/studio-globals-imports.patch` | Its three `@import` name their monorepo's `config` package; here, its relative path in the copy. |
| `packages/common/index.tsx` | `patches/common-index-two-pieces.patch` | Only `framework.tsx` and `helpers.ts` are copied from `common`: the index re-exports them alone. |
| `packages/ui/src/components/Button/Button.tsx` | `patches/ui-button-icon-opacity.patch` | A solid button's icon, without visible seams. A fix. |
| `packages/ui/src/components/hooks/use-horizontal-scroll.ts` | `patches/ui-horizontal-scroll-content.patch` | A table's scroll shadow when its rows arrive after it mounts. A fix. |
| `packages/ui-patterns/src/Chart/index.tsx` | `patches/ui-chart-sparkline-gradient-id.patch` | One gradient id per sparkline. A fix. |
| `packages/ui-patterns/src/Chart/charts/chart-line.tsx` | `patches/ui-chart-line-dashed-now.patch` | The Measures lines: a dashed projection to the reset, the present as a vertical line, a reference line's label, and the dot of a lone value between two gaps. An addition and a fix. |
| `packages/ui-patterns/src/Chart/charts/chart-bar.tsx` | `patches/ui-chart-bar-share-line.patch` | The Measures bars: a share from 0 to 1 drawn as a line over the bars, on a % axis on the right. An addition. |
