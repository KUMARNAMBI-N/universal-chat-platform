from dataclasses import dataclass
from typing import Literal

PlatformPlane = Literal["shared_core", "internal_erp", "solution_engine", "client_solution"]
ModuleStatus = Literal["foundation", "planned"]


@dataclass(frozen=True)
class ModuleDescriptor:
    code: str
    name: str
    plane: PlatformPlane
    version: str
    status: ModuleStatus
    dependencies: tuple[str, ...]
    description: str


PLATFORM_MODULES: tuple[ModuleDescriptor, ...] = (
    # Shared Core
    ModuleDescriptor(
        "identity",
        "Identity & Access Management",
        "shared_core",
        "0.1.0",
        "foundation",
        (),
        "Users, roles, permissions, JWT auth, and MFA.",
    ),
    ModuleDescriptor(
        "tenants",
        "Tenant Management",
        "shared_core",
        "0.1.0",
        "foundation",
        ("identity",),
        "Multi-tenant lifecycle, branding, domains, and RLS boundaries.",
    ),
    ModuleDescriptor(
        "module_registry",
        "Reusable Module Engine",
        "shared_core",
        "0.1.0",
        "foundation",
        ("tenants",),
        "Module definitions, dependency graph, and per-tenant activation.",
    ),
    ModuleDescriptor(
        "audit",
        "Audit & Governance",
        "shared_core",
        "0.1.0",
        "foundation",
        ("identity", "tenants"),
        "Immutable audit trail, outbox events, and compliance exports.",
    ),
    ModuleDescriptor(
        "notifications",
        "Notification System",
        "shared_core",
        "0.1.0",
        "planned",
        ("tenants",),
        "Email, in-app, webhook, and WhatsApp notification dispatch.",
    ),
    ModuleDescriptor(
        "billing",
        "Subscriptions & Usage Metering",
        "shared_core",
        "0.1.0",
        "planned",
        ("tenants",),
        "Plans, usage-based AI/storage metering, and entitlements.",
    ),
    ModuleDescriptor(
        "analytics",
        "Platform & Client Analytics",
        "shared_core",
        "0.1.0",
        "planned",
        ("tenants",),
        "Business, website, chatbot, AI cost, and project telemetry.",
    ),
    ModuleDescriptor(
        "deployment",
        "Deployment & Infrastructure",
        "shared_core",
        "0.1.0",
        "planned",
        ("tenants",),
        "Environments, custom domains, SSL automation, backups, rollbacks.",
    ),
    # Internal ERP
    ModuleDescriptor(
        "organization",
        "Organization & HR",
        "internal_erp",
        "0.1.0",
        "planned",
        ("identity",),
        "Companies, departments, employees, teams, attendance, leave.",
    ),
    ModuleDescriptor(
        "crm",
        "Internal CRM",
        "internal_erp",
        "0.1.0",
        "planned",
        ("identity", "organization"),
        "Leads, contacts, sales pipelines, follow-ups, activities.",
    ),
    ModuleDescriptor(
        "clients",
        "Client Management",
        "internal_erp",
        "0.1.0",
        "planned",
        ("crm", "tenants"),
        "Client onboarding, profiles, agreements, and tenant provisioning.",
    ),
    ModuleDescriptor(
        "services",
        "Service Catalogue",
        "internal_erp",
        "0.1.0",
        "planned",
        ("module_registry",),
        "Service categories, packages, pricing, add-ons, dependencies.",
    ),
    ModuleDescriptor(
        "projects",
        "Sales & Project Delivery",
        "internal_erp",
        "0.1.0",
        "planned",
        ("clients", "services", "organization"),
        "Proposals, contracts, projects, milestones, tasks, approvals.",
    ),
    ModuleDescriptor(
        "finance",
        "Finance & Invoicing",
        "internal_erp",
        "0.1.0",
        "planned",
        ("clients", "billing"),
        "Invoices, payments, expenses, refunds, financial reporting.",
    ),
    ModuleDescriptor(
        "support",
        "Support & Maintenance",
        "internal_erp",
        "0.1.0",
        "planned",
        ("clients", "projects"),
        "Tickets, bug tracking, SLAs, maintenance schedules, incidents.",
    ),
    # Solution Building Engine
    ModuleDescriptor(
        "websites",
        "Website Builder",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "deployment"),
        "Drag-and-drop page builder, versioning, SEO, atomic publishing.",
    ),
    ModuleDescriptor(
        "cms",
        "Headless CMS",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "websites"),
        "Structured collections, blogs, media assets, and forms.",
    ),
    ModuleDescriptor(
        "applications",
        "Application Builder",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "module_registry"),
        "Custom portals, dashboards, form builder, schema-driven CRUD.",
    ),
    ModuleDescriptor(
        "ai",
        "AI Core & Model Routing",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "billing"),
        "OpenAI/OpenRouter routing, prompt versioning, AI cost ledger.",
    ),
    ModuleDescriptor(
        "knowledge",
        "Knowledge Base & RAG",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "ai"),
        "Document ingestion, chunking, pgvector embeddings, hybrid search.",
    ),
    ModuleDescriptor(
        "chatbots",
        "Chatbot Platform",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "ai", "knowledge"),
        "Bot studio, embeddable widgets, conversations, human handover.",
    ),
    ModuleDescriptor(
        "agents",
        "AI Agents (LangGraph)",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "ai", "knowledge"),
        "Stateful tool-calling agents with RBAC and human approvals.",
    ),
    ModuleDescriptor(
        "workflows",
        "Workflow Automation",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants", "integrations"),
        "Visual DAG builder, triggers, retries, DLQ, execution history.",
    ),
    ModuleDescriptor(
        "integrations",
        "Integration Hub",
        "solution_engine",
        "0.1.0",
        "planned",
        ("tenants",),
        "API keys, signed webhooks, OAuth2 vault, third-party connectors.",
    ),
    # Client Solutions
    ModuleDescriptor(
        "ecommerce",
        "E-Commerce Runtime",
        "client_solution",
        "0.1.0",
        "planned",
        ("tenants", "websites", "integrations"),
        "Stores, products, variants, inventory, cart, checkout, orders.",
    ),
)
