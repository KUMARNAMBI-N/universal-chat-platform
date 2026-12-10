# Project Vision — Universal Business Solutions Platform

## 1. Executive Summary

The **Universal Business Solutions Platform** is a multi-tenant enterprise ERP combined with a reusable digital solutions development and delivery platform. It enables our internal organization to manage its own operations (sales, clients, HR, projects, contracts, billing, support) while using a unified **Solution Building Engine** to assemble, configure, deploy, and operate independent digital products for clients.

## 2. Three-Layer Architectural Separation

A foundational principle of this platform is strict separation across three distinct planes:

| Plane | Primary Users | Responsibility | Isolation Level |
| :--- | :--- | :--- | :--- |
| **1. Internal ERP** | Internal staff (executives, sales, PMs, engineers, finance, HR, support) | Manage company org, leads, clients, proposals, contracts, projects, tasks, billing, and SLAs | Platform-internal (`scope = internal`); never exposed to client public APIs |
| **2. Solution Building Engine** | Internal solution engineers & authorized power users | Reusable modules, templates, Website/CMS Builder, App/Form Builder, AI/Chatbot/Agent Studio, Workflow Engine, Integration Hub | Control-plane authoring; versioned, validated artifacts published to runtime |
| **3. Client Solutions** | Client admins, client end-users, public visitors | Independently branded and configured websites, e-commerce stores, portals, chatbots, AI agents, and custom business apps | Strict tenant isolation (PostgreSQL RLS + domain/token resolution + isolated object storage prefixes) |

## 3. Supported Solution Categories

The platform is engineered to build, deploy, and operate:

1. **Web Presence & Commerce**: Business websites, landing pages, educational sites, custom CMS sites, and full e-commerce storefronts.
2. **Portals & Custom Apps**: Customer portals, employee portals, admin dashboards, and schema-driven CRUD/form business applications.
3. **AI & Conversational Systems**: Customer support chatbots, document RAG assistants, industry-specific AI assistants, and tool-calling autonomous AI agents with human-in-the-loop approvals.
4. **Automation & Integrations**: Event/schedule/webhook-driven workflows, third-party OAuth integrations (email, WhatsApp, payments, Google, Microsoft, external CRMs).
5. **Vertical Business Modules**: Booking management, education management, HR, inventory, and customer support modules enabled per tenant via the Module Registry.

## 4. Long-Term Extensibility Goals

- **Plugin/Module First**: New business verticals register via the `module_registry` with explicit manifests, migrations, permissions, and UI extension points—without modifying core platform code.
- **Modular Monolith to Selective Extraction**: Start as a well-bounded modular monolith for operational velocity and transactional integrity; extract high-scale subsystems (AI/RAG runtime, workflow runner, public website renderer) into standalone services only when load or isolation demands it.
- **Multi-Tenant by Default**: Every client receives independent branding, custom domains, users, RBAC policies, AI model budgets, data retention, and deployment environments.
