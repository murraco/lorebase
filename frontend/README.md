# Lorebase frontend

The Angular app for Lorebase: chat with cited answers, a corpus browser, a panel with usage metrics, and the source and status dialogs. It uses standalone components and signals; pages are in `src/app/features/` and services in `src/app/core/`.

## Run it

Use Node 24 (`.nvmrc`). Angular CLI 22 does not support Node 25.

```bash
npm ci
npm start
```

`npm start` serves the app at `http://localhost:4200` with live reload. The app calls the API on its own origin (`/api/...`) so the Django session and CSRF cookies are sent back, which means the dev server needs a proxy that forwards `/api` to the backend. Save this as a `proxy.conf.json` of your own and start with `npm start -- --proxy-config proxy.conf.json`:

```json
{
  "/api": { "target": "http://localhost:8000", "secure": false }
}
```

To see the whole app without a dev server, run the Docker Compose stack from the repository root (see the [Quick start](../README.md#quick-start)): its Nginx container serves the production build at `http://localhost:8080` and proxies `/api` to the backend.

## Test, lint and build

```bash
npm test           # Vitest through the Angular unit-test builder
npm run lint       # ESLint with angular-eslint
npm run build      # production build into dist/frontend/browser
```

## The API client

`src/app/core/api/schema.d.ts` holds the TypeScript types of the backend API and is generated, so don't edit it. After changing a Django serializer or view, regenerate it:

```bash
npm run generate:api
```

The script runs `manage.py spectacular` in `../backend` (through `uv`, no running server needed) and feeds the OpenAPI schema it writes to `openapi-typescript`. Requests go through `openapi-fetch` in `src/app/core/api/client.ts`, which adds the CSRF header. `.npmrc` sets `legacy-peer-deps` because `openapi-typescript` still declares a TypeScript 5 peer while the app uses TypeScript 6.
