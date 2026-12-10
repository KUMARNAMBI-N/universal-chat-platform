import type { APIErrorEnvelope, APIResponse, HealthStatus, PlatformModule } from "@ubp/shared";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string | null;

  constructor(message: string, status: number, code: string, requestId?: string | null) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export interface ApiClientConfig {
  baseUrl: string;
  getAccessToken?: () => string | null;
  getActiveTenantId?: () => string | null;
}

export class ApiClient {
  private readonly config: ApiClientConfig;

  constructor(config: ApiClientConfig) {
    this.config = config;
  }

  async request<T>(path: string, init?: RequestInit): Promise<APIResponse<T>> {
    const headers = new Headers(init?.headers);
    headers.set("Accept", "application/json");
    if (init?.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    const token = this.config.getAccessToken?.();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }

    const tenantId = this.config.getActiveTenantId?.();
    if (tenantId) {
      headers.set("X-Tenant-ID", tenantId);
    }

    const response = await fetch(`${this.config.baseUrl}${path}`, {
      ...init,
      headers,
    });

    if (!response.ok) {
      let code = "HTTP_ERROR";
      let message = `Request failed with status ${response.status}`;
      let requestId: string | null = null;
      try {
        const body = (await response.json()) as APIErrorEnvelope;
        if (body?.error) {
          code = body.error.code;
          message = body.error.message;
          requestId = body.error.request_id ?? null;
        }
      } catch {
        // Fallback to HTTP status text
      }
      throw new ApiClientError(message, response.status, code, requestId);
    }

    return (await response.json()) as APIResponse<T>;
  }

  getHealth(): Promise<APIResponse<HealthStatus>> {
    return this.request<HealthStatus>("/health");
  }

  getModules(plane?: string): Promise<APIResponse<PlatformModule[]>> {
    const query = plane ? `?plane=${encodeURIComponent(plane)}` : "";
    return this.request<PlatformModule[]>(`/internal/modules${query}`);
  }
}
