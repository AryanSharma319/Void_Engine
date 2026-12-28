# Void Engine frontend redesign

This update keeps the existing React + TypeScript + Vite application structure and backend service layer. No backend endpoints, request payloads, persistence schemas, or dependencies were intentionally changed.

## UI changes

- Rebuilt the application shell with a collapsible navigation rail, top breadcrumb/status bar, local-first visual identity, and consistent spacing/typography.
- Applied a unified dark glass/gradient design system across Dashboard, Model Explorer, Installed Models, Downloads, Chat, Hardware Monitor, Settings, and Diagnostics.
- Added screen-specific layout refinements for model cards, resource metrics, tables, settings panels, and download cards.
- Added responsive layouts, reduced-motion support, hover/route/message transitions, progress animation, and consistent empty/loading/error surfaces.
- Removed external font loading; the UI uses system font stacks so it does not need a font CDN at runtime.

## Chat changes

- Conversation history and message transcript have independent vertical scroll containers and visible scrollbar styling.
- Added history search, active conversation styling, new conversation, rename, delete, and a show/hide history control.
- Conversation switching fetches the selected conversation's messages and guards against stale responses.
- Switching away from a streaming conversation aborts the client stream and requests generation cancellation from the backend.
- Streaming output auto-scrolls while the user is near the bottom; a “Latest message” control appears when the user scrolls upward.
- Added an empty-state welcome view, prompt suggestions, runtime status, and a fixed composer.

## Install

```bash
cd app
npm ci
npm run dev
```

## Verification

All TypeScript and TSX source files passed a TypeScript transpilation/syntax check. A full `npm run build` could not be completed in this environment because dependency installation (`npm ci`) timed out while reaching the npm registry; the partially populated `node_modules` directory was removed from the deliverable. Run `npm ci && npm run build` locally to complete the production build check.
