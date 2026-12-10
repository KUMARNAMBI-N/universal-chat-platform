import { ApiClient } from "@ubp/api-client";
import { useAuthStore } from "@ubp/auth";

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export const apiClient = new ApiClient({
  baseUrl: apiBaseUrl,
  getAccessToken: () => useAuthStore.getState().accessToken,
  getActiveTenantId: () => useAuthStore.getState().activeTenantId,
});
