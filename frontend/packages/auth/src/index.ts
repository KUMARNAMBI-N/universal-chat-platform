import { create } from "zustand";
import type { UserPrincipal } from "@ubp/shared";

export interface AuthState {
  principal: UserPrincipal | null;
  accessToken: string | null;
  activeTenantId: string | null;
  setSession: (principal: UserPrincipal, accessToken: string) => void;
  setActiveTenantId: (tenantId: string | null) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  principal: null,
  accessToken: null,
  activeTenantId: null,
  setSession: (principal, accessToken) =>
    set({
      principal,
      accessToken,
      activeTenantId: principal.tenantId ?? null,
    }),
  setActiveTenantId: (tenantId) => set({ activeTenantId: tenantId }),
  clearSession: () => set({ principal: null, accessToken: null, activeTenantId: null }),
}));

export interface NavItem {
  label: string;
  to: string;
  requiredRoles?: string[];
  plane?: string;
}

export function filterNavigationByRole(items: NavItem[], userRoles: string[]): NavItem[] {
  return items.filter((item) => {
    if (!item.requiredRoles || item.requiredRoles.length === 0) {
      return true;
    }
    return item.requiredRoles.some((role) => userRoles.includes(role));
  });
}
