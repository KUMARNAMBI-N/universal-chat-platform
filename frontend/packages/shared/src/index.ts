export type PlatformPlane =
  | "shared_core"
  | "internal_erp"
  | "solution_engine"
  | "client_solution";

export type ModuleStatus = "foundation" | "planned";

export interface PlatformModule {
  code: string;
  name: string;
  plane: PlatformPlane;
  version: string;
  status: ModuleStatus;
  dependencies: string[];
  description: string;
}

export interface HealthStatus {
  status: string;
  service: string;
  version: string;
  environment: string;
}

export interface APIResponse<T> {
  data: T;
  meta: {
    request_id: string | null;
  };
}

export interface APIErrorEnvelope {
  error: {
    code: string;
    message: string;
    details: Array<{ field?: string | null; message: string }>;
    request_id?: string | null;
  };
}

export interface UserPrincipal {
  id: string;
  email: string;
  fullName: string;
  scope: "internal" | "tenant";
  tenantId?: string | null;
  roles: string[];
}

export const PLANE_LABELS: Record<PlatformPlane, string> = {
  shared_core: "Shared Core",
  internal_erp: "Internal ERP",
  solution_engine: "Solution Engine",
  client_solution: "Client Solutions",
};
