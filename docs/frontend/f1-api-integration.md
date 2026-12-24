# IFI Frontend F1 — API Integration & Security

## 1. Centralized Client (`frontend/src/services/apiClient.ts`)
- Configured via `VITE_API_BASE_URL` (defaults to `http://localhost:8000/api/v1` in development; see `frontend/.env.example`).
- Automatically injects `Authorization: Bearer <access_token>`.
- Single-flight refresh-on-401 (`POST /api/v1/auth/refresh`) with automatic logout callback on refresh failure.
- Propagates `AbortSignal` for TanStack Query cancellation and normalizes network errors (`BACKEND_UNAVAILABLE`) vs HTTP/API errors (`ApiError`).

## 2. Token Storage Threat Assessment
- **Access Token:** Held strictly in JavaScript module memory (`inMemoryAccessToken`) to minimize persistence exposure.
- **Refresh Token:** Stored in `sessionStorage` (`ifi_refresh_token`) so page reloads within the same tab restore the session via rotating `POST /api/v1/auth/refresh`, while closing the tab clears it. Backend refresh-token rotation + replay detection (`REFRESH_TOKEN_REUSE_DETECTED`) mitigates replay risk. For hardened production deployments, HttpOnly/Secure/SameSite cookies can be adopted if the backend is extended to set them.
