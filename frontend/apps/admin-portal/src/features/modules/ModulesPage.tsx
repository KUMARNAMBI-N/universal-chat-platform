import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { PLANE_LABELS, type PlatformModule, type PlatformPlane } from "@ubp/shared";
import { Badge, Button, DataTable, PageHeader } from "@ubp/ui";
import { apiClient } from "@/lib/api";

const PLANE_FILTERS: Array<{ value: PlatformPlane | "all"; label: string }> = [
  { value: "all", label: "All Planes" },
  { value: "shared_core", label: "Shared Core" },
  { value: "internal_erp", label: "Internal ERP" },
  { value: "solution_engine", label: "Solution Engine" },
  { value: "client_solution", label: "Client Solutions" },
];

export function ModulesPage() {
  const [selectedPlane, setSelectedPlane] = useState<PlatformPlane | "all">("all");

  const modulesQuery = useQuery({
    queryKey: ["modules", selectedPlane],
    queryFn: () => apiClient.getModules(selectedPlane === "all" ? undefined : selectedPlane),
  });

  const columns = useMemo<ColumnDef<PlatformModule, unknown>[]>(
    () => [
      {
        accessorKey: "code",
        header: "Code",
        cell: (info) => <code className="font-mono text-xs">{String(info.getValue())}</code>,
      },
      { accessorKey: "name", header: "Module" },
      {
        accessorKey: "plane",
        header: "Architectural Plane",
        cell: (info) => {
          const plane = info.getValue() as PlatformPlane;
          return <Badge tone="info">{PLANE_LABELS[plane]}</Badge>;
        },
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: (info) => {
          const status = String(info.getValue());
          return (
            <Badge tone={status === "foundation" ? "success" : "neutral"}>{status}</Badge>
          );
        },
      },
      { accessorKey: "description", header: "Responsibility" },
    ],
    []
  );

  return (
    <div>
      <PageHeader
        title="Module Registry"
        description="Bounded domains registered in the modular monolith and their architectural planes."
      />

      <div className="mb-4 flex flex-wrap gap-2">
        {PLANE_FILTERS.map((filter) => (
          <Button
            key={filter.value}
            type="button"
            variant={selectedPlane === filter.value ? "primary" : "secondary"}
            onClick={() => setSelectedPlane(filter.value)}
          >
            {filter.label}
          </Button>
        ))}
      </div>

      {modulesQuery.isLoading ? (
        <div className="py-8 text-sm text-slate-500">Loading module registry...</div>
      ) : modulesQuery.isError ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
          Start the FastAPI backend on port 8000 to load live module registry data.
        </div>
      ) : (
        <DataTable data={modulesQuery.data?.data ?? []} columns={columns} />
      )}
    </div>
  );
}
