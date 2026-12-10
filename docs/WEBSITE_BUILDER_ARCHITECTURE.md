# Website Builder & Publishing Architecture

## 1. Core Principle: Structured Schema, Never Untrusted Server Code

Client websites are represented as **versioned, strongly-typed JSON component trees** validated against a component registry schema—never raw server-executed templates (such as Jinja2/Python evaluated from user input).

## 2. Authoring vs. Publishing Separation

```mermaid
flowchart LR
    Studio["Website Builder Studio\n(React Drag-and-Drop Editor)"] -->|Draft JSON Save| API["Builder API\n(/api/v1/tenant/websites)"]
    API --> DraftDB["PostgreSQL\nbuilder.pages (draft)"]
    API -->|Publish Action| Job["Celery Publish Worker"]
    Job --> Snapshot["Immutable Snapshot\nbuilder.page_versions (vN)"]
    Job --> Bundle["Rendered Static HTML + JSON\nS3 / CDN Bucket"]
    Visitor["Public Visitor\n(client-domain.com)"] --> CDN["Nginx / CDN Edge"]
    CDN --> Bundle
```

## 3. Key Architectural Capabilities

- **Component Registry**: Versioned catalog of sections and blocks (Hero, Navbar, Pricing, Blog Grid, Product List, Form, Chat Widget) with Zod/JSON-Schema prop definitions and responsive breakpoint overrides.
- **CMS & Dynamic Collections**: Structured content models (Blog Posts, Courses, Case Studies, Team Members) stored in `builder.cms_collections` and `builder.cms_entries`, bound to page templates via declarative bindings.
- **Media Management**: Direct-to-S3 presigned uploads under `tenants/{tenant_id}/media/`, with async image optimization (WebP/AVIF variants) via Celery.
- **Forms & Lead Capture**: Declarative form definitions submitting to `/api/v1/public/forms/{form_id}/submissions` with rate limiting, honeypot/anti-spam checks, and optional workflow triggers.
- **SEO & Metadata**: Per-page canonical URL, OpenGraph/Twitter tags, structured JSON-LD, auto-generated `sitemap.xml` and `robots.txt`.
- **Immutable Versioning & Instant Rollback**: Publishing creates an immutable `page_versions` / `site_release` snapshot and atomically flips the active release pointer. Rolling back simply repoints the active release to version `N-1`.

## 4. Security Boundaries for Published Sites

- Published client websites are served strictly from client subdomains (`{slug}.sites.platform.com`) or verified custom domains—**never** from the internal admin portal origin (`admin.platform.com`).
- Any custom HTML/embed blocks are sanitized and constrained by strict per-site Content Security Policy (CSP) headers.
- Dynamic widgets (E-commerce cart, Chat widget, Forms) communicate exclusively with `/api/v1/public/*` endpoints scoped to that tenant.
