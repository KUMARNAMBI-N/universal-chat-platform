import { createBrowserRouter } from "react-router-dom";
import { AppShell } from "@/layouts/AppShell";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { ModulesPage } from "@/features/modules/ModulesPage";
import { LoginPage } from "@/features/auth/LoginPage";

export const router = createBrowserRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: "modules", element: <ModulesPage /> },
      { path: "login", element: <LoginPage /> },
    ],
  },
]);
