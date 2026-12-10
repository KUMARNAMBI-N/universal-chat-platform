# Entity-Relationship Diagram (Core & Cross-Domain)

## 1. Core Multi-Tenant & Identity ER Diagram

```mermaid
erDiagram
    TENANTS ||--o{ TENANT_DOMAINS : has
    TENANTS ||--o{ TENANT_MODULES : enables
    TENANTS ||--o{ USER_ROLES : scopes
    TENANTS ||--o{ AUDIT_LOGS : records

    MODULE_DEFINITIONS ||--o{ TENANT_MODULES : instantiated_as

    USERS ||--o{ USER_ROLES : assigned
    ROLES ||--o{ USER_ROLES : grants
    ROLES ||--o{ ROLE_PERMISSIONS : includes
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : granted_by

    TENANTS {
        uuid id PK
        citext slug UK
        varchar name
        varchar status
        varchar plan_tier
        jsonb branding
        jsonb settings
        timestamptz created_at
        timestamptz updated_at
        timestamptz deleted_at
    }

    TENANT_DOMAINS {
        uuid id PK
        uuid tenant_id FK
        citext domain UK
        boolean is_primary
        boolean is_verified
        varchar ssl_status
    }

    USERS {
        uuid id PK
        citext email UK
        varchar full_name
        varchar password_hash
        varchar account_type
        boolean is_active
        boolean mfa_enabled
        timestamptz last_login_at
        timestamptz deleted_at
    }

    ROLES {
        uuid id PK
        uuid tenant_id FK "NULL for platform roles"
        varchar code
        varchar name
        varchar scope "internal | tenant"
        boolean is_system
    }

    PERMISSIONS {
        uuid id PK
        varchar code UK
        varchar module_code
        varchar description
    }

    MODULE_DEFINITIONS {
        uuid id PK
        varchar code UK
        varchar name
        varchar plane "internal_erp | engine | client_solution"
        varchar version
        jsonb dependencies
        boolean is_active
    }

    TENANT_MODULES {
        uuid id PK
        uuid tenant_id FK
        uuid module_id FK
        boolean is_enabled
        jsonb config
        timestamptz enabled_at
    }

    AUDIT_LOGS {
        uuid id PK
        uuid tenant_id FK "NULL for platform-wide"
        uuid actor_id FK
        varchar action
        varchar resource_type
        varchar resource_id
        jsonb metadata
        inet ip_address
        timestamptz created_at
    }
```

## 2. Internal ERP to Client Solution Bridge

```mermaid
erDiagram
    ERP_CLIENTS ||--o| TENANTS : provisions
    ERP_CLIENTS ||--o{ ERP_PROJECTS : commissions
    ERP_CLIENTS ||--o{ ERP_INVOICES : billed
    ERP_PROJECTS ||--o{ ERP_TASKS : contains

    TENANTS ||--o{ BUILDER_WEBSITES : owns
    TENANTS ||--o{ AI_BOTS : owns
    TENANTS ||--o{ AI_KNOWLEDGE_BASES : owns
    TENANTS ||--o{ WORKFLOWS : owns
    TENANTS ||--o{ COMMERCE_STORES : owns

    BUILDER_WEBSITES ||--o{ BUILDER_PAGES : contains
    AI_KNOWLEDGE_BASES ||--o{ AI_DOCUMENTS : stores
    AI_DOCUMENTS ||--o{ AI_DOCUMENT_CHUNKS : embedded_into
```

Notice the strict boundary: `ERP_CLIENTS` holds a nullable `tenant_id` reference pointing to the provisioned `TENANTS` record. Client runtime entities (`BUILDER_WEBSITES`, `AI_BOTS`, `COMMERCE_STORES`, `WORKFLOWS`) **never** hold foreign keys back into `erp.*` tables.
