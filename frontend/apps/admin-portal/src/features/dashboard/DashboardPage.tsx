import { useQuery } from "@tanstack/react-query";
import { Badge, Card, PageHeader } from "@ubp/ui";
import { apiClient } from "@/lib/api";

const PLANES = [
  {
    title: "Plane 1: Internal ERP",
    description:
      "Company HR, CRM, Client Onboarding, Projects, Service Catalogue, Finance & Support.",
    isolation: "Internal Scope Only",
  },
  {
    title: "Plane 2: Solution Building Engine",
    description:
      "Website Builder, Headless CMS, App Builder, AI/RAG Studio, LangGraph Agents & Workflows.",
    isolation: "Versioned Control Plane",
  },
  {
    title: "Plane 3: Client Solutions",
    description:
      "Independently branded websites, E-Commerce stores, portals, and AI assistants per tenant.",
    isolation: "PostgreSQL RLS Enforced",
  },
];

export function DashboardPage() {
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => apiClient.getHealth(),
  });

  const modulesQuery = useQuery({
    queryKey: ["modules"],
    queryFn: () => apiClient.getModules(),
  });

  return (
    <div>
      <PageHeader
        title="Platform Architecture Overview"
        description="Multi-tenant enterprise ERP combined with a reusable digital solutions development platform."
        actions={
          <Badge tone={healthQuery.isSuccess ? "success" : "warning"}>
            {healthQuery.isSuccess
              ? `API ${healthQuery.data.data.status.toUpperCase()} (v${healthQuery.data.data.version})`
              : "API Offline / Dev Mode"}
          </Badge>
        }
      />

      <div className="mb-6 grid gap-4 md:grid-cols-3">
        {PLANES.map((plane) => (
          <Card key={plane.title}>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                {plane.title}
              </h2>
              <Badge tone="info">{plane.isolation}</Badge>
            </div>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">{plane.description}</p>
          </Card>
        ))}
      </div>

      <Card>
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          Registered Domain Modules
        </h3>
        <p className="mt-2 text-3xl font-bold text-slate-900 dark:text-white">
          {modulesQuery.isSuccess ? modulesQuery.data.data.length : 25}
        </p>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Bounded modules across Shared Core, Internal ERP, Solution Engine, and Client Runtime.
        </p>
      </Card>
    </div>
  );
}
