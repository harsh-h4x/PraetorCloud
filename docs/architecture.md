# PraetorCloud architecture

PraetorCloud is a persistent governance review service for normalized, non-sensitive
infrastructure inputs. It calculates review evidence and records human decisions;
it does not deploy cloud infrastructure or connect to cloud accounts.

```mermaid
flowchart TB
    subgraph Client["Browser / API client"]
        UI["Same-origin workspace<br/>Bearer token retained in tab memory"]
        CLI["Versioned REST client"]
    end
    subgraph Service["FastAPI application · v1 API"]
        HTTP["HTTP request boundary<br/>JSON size limits · CSP · no-store"]
        Auth["Bearer digest lookup<br/>Active member · role · organization"]
        Reviews["Review workflow<br/>Submit · list · retrieve · export"]
        Decisions["Independent decision workflow<br/>Different reviewer · single decision"]
        Members["Administrator member lifecycle<br/>Issue and revoke"]
        Status["Public health context<br/>Authenticated read · reviewer/admin refresh"]
        Plan["Normalized Terraform plan<br/>Static supplied rate assumptions"]
        Inventory["Supplied inventory<br/>Governance controls · drift · budget"]
        Health["Fixed-source summaries<br/>Size/time bounds · no redirect · no raw payload"]
    end
    subgraph Data["Persistent database"]
        DB[("PostgreSQL for hosted use<br/>SQLite for local development")]
        Tables["Organization/member/review/decision tables<br/>Schema migrations and shared public cache"]
    end
    subgraph Public["Official public sources · read only"]
        Azure["Azure status RSS"]
        GitHub["GitHub overall developer-platform status"]
    end
    UI --> HTTP
    CLI --> HTTP
    HTTP --> Auth
    Auth --> Reviews
    Auth --> Decisions
    Auth --> Members
    Auth --> Status
    Reviews --> Plan
    Reviews --> Inventory
    Auth --> DB
    Members --> DB
    Reviews --> DB
    Decisions --> DB
    Status --> DB
    Status --> Health
    Health --> Azure
    Health --> GitHub
    DB --- Tables
```

Public landing and health/OpenAPI routes contain no tenant records. Authenticated
requests cross the bearer boundary before reading or writing any review records.
The health-source cache is shared across organizations because it contains only
public summaries; no requesting member, organization, raw feed or credential
is retained. Refresh is manual and has a persistent source-wide cooldown.

## Data model

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ PRINCIPALS : contains
    ORGANIZATIONS ||--o{ REVIEWS : owns
    PRINCIPALS ||--o{ REVIEWS : submits
    REVIEWS ||--o| DECISIONS : receives
    PRINCIPALS ||--o{ DECISIONS : records
    ORGANIZATIONS {
        text id PK
        text created_at
    }
    PRINCIPALS {
        text id PK
        text org_id FK
        text label
        text role
        text token_hash UK
        int active
    }
    REVIEWS {
        text id PK
        text org_id FK
        text creator_id FK
        text kind
        text report_sha256
        text report_json
    }
    DECISIONS {
        text review_id PK
        text org_id FK
        text reviewer_id FK
        text decision
        text created_at
    }
    PUBLIC_HEALTH_REFRESH {
        text provider PK
        text next_refresh_at
    }
    PUBLIC_HEALTH_SNAPSHOTS {
        text id PK
        text provider
        text observed_at
        text outcome
        text summary_json
        text error
    }
    SCHEMA_MIGRATIONS {
        int version PK
    }
```

The diagram omits some ordinary fields for readability. Composite organization
foreign keys prevent cross-organization review creators and reviewers. Application
queries also derive organization from the authenticated principal, never request
input. The decision primary key allows one decision per review, and the service
requires a different member from the submitter.

## Deployment boundary

The same application is exported by `main.py` for a Vercel FastAPI function, or
by `controlplane:app` for Docker/Uvicorn. Hosted mode requires an external
PostgreSQL database using verified TLS; the service has no durable local-hosted
disk dependency. The public GitHub Pages preview is a separate synthetic,
client-side demonstration and does not access the private review service.
A live deployment URL and provider availability must be verified separately.

## Operational limits

Bearer digests are persisted, not plaintext tokens; authentication is manual
token issuance/revocation, not SSO, MFA or a production identity provider.
The service is not a compliance certification, enterprise control plane, or
cloud-account posture scanner. It lacks independent security assessment,
production traffic limiting beyond source cooldown and payload/record bounds,
high-availability validation, and verified backup restoration.
See [service documentation](service.md), [API specification](openapi.json),
and [measured local latency benchmark](benchmark.md).
