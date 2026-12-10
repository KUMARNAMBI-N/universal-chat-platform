import { NavLink, Outlet } from "react-router-dom";
import { filterNavigationByRole, useAuthStore, type NavItem } from "@ubp/auth";
import { Badge, Button } from "@ubp/ui";
import { useTheme } from "@/app/providers";

const NAV_ITEMS: NavItem[] = [
  { label: "Platform Overview", to: "/" },
  { label: "Module Registry", to: "/modules" },
  { label: "Sign In", to: "/login" },
];

export function AppShell() {
  const { theme, toggleTheme } = useTheme();
  const principal = useAuthStore((s) => s.principal);
  const visibleNav = filterNavigationByRole(NAV_ITEMS, principal?.roles ?? []);

  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <aside className="w-full border-b border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 md:w-64 md:border-b-0 md:border-r">
        <div className="mb-6">
          <div className="text-sm font-bold tracking-tight text-slate-900 dark:text-white">
            Universal Business Platform
          </div>
          <div className="mt-1 flex items-center gap-2">
            <Badge tone="info">Phase 0 Foundation</Badge>
          </div>
        </div>

        <nav className="flex flex-row gap-1 md:flex-col" aria-label="Main navigation">
          {visibleNav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                `rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-slate-900 text-white dark:bg-indigo-600"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Internal ERP &amp; Solution Building Studio
          </div>
          <div className="flex items-center gap-3">
            <span className="text-xs text-slate-500 dark:text-slate-400">
              {principal ? principal.email : "Guest Preview"}
            </span>
            <Button variant="secondary" type="button" onClick={toggleTheme}>
              {theme === "light" ? "Dark Mode" : "Light Mode"}
            </Button>
          </div>
        </header>

        <main className="flex-1 p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
