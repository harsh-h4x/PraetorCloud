# PraetorCloud review service

## Boundaries

This service stores normalized governance input reports and their review decisions.
It does not accept full Terraform plans, provider credentials, or live account enumeration,
and it cannot execute a deployment, change, rollback or remediation. Approval refers to
the review record only. Never submit sensitive plan fragments or personal data. Report
and export hashes detect accidental changes; they are not digital signatures.

Architecture: ASGI/FastAPI -> role and organization checks -> transactional review store.
The version-1 migration creates organizations, credential hashed principals, reviews,
decisions and tenant-scoped foreign keys. A separate schema_migrations table records the
schema version; startup is idempotent. Version 2 adds a shared public service-health summary cache and per-source cooldown. SQLite stores local data; PostgreSQL is the
hosted database path. Both adapters use parameterized queries. A PostgreSQL deployment
should require TLS and enforce restricted credentials and access controls at the provider.

| Role | Read reviews/export | Submit review | Decide another member's review | Manage members |
|---|---|---|---|---|
| Viewer | Yes | No | No | No |
| Reviewer | Yes | Yes | Yes | No |
| Admin | Yes | Yes | Yes | Yes |

A decision is single-write and requires another principal, even for admins.
Members are provisioned by their organization's admins; the initial admin is provisioned
by an operator, via a one-time token. Bearer credentials are generated using the standard
library's cryptographic randomness (32 bytes, URL-safe encoded); only SHA-256 token
digests persist. They remain valid until revoked. There are no cookie sessions or
cross-origin permissions; clients must send explicit Authorization headers. No password
login, OIDC, MFA, self-registration, refresh tokens, or external identity federation is
implemented yet. Do not use the current service for regulated or confidential workloads.
Review quotas are bounded at 2,000 records per organization; the raw API body limit is
1 MiB. Upstream request and resource rate limiting, monitoring, disaster recovery,
backup/restore verification, credential expiry workflows, independent security review,
and accessibility testing remain production hardening items.

## API workflow

Use a client that stores the bearer token securely; never commit it. The examples below
use a shell variable set privately (avoid command-line history).

```sh
read -rs TOKEN
export TOKEN
curl --fail-with-body -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8080/api/v1/me
```

- POST /api/v1/members (admin): {"label":"reviewer","role":"reviewer"} returns a newly generated token exactly once. Share it via a secure channel. It must never be logged.
- POST /api/v1/reviews (reviewer/admin): {"kind":"plan","budget":"100","plan":{"resource_changes":[{"type":"aws_instance","change":{"actions":["create"]}}]},"rates":{"aws_instance":"120"}}.
- Alternatively use {"kind":"posture","budget":"100","before":{...},"after":{...}}, with the two normalized inventory fixtures.
- GET /api/v1/reviews?limit=50&offset=0, or GET /api/v1/reviews/{id}.
- POST /api/v1/reviews/{id}/decision with a different reviewer's credential and {"decision":"approve_review","note":"Reviewed the supplied estimates"} (or "request_changes").
- GET /api/v1/reviews/{id}/export returns the immutable report, recorded decision and export hash.
- DELETE /api/v1/members/{id} revokes a member credential, preserving historic decisions.
- GET /health checks schema availability; GET /openapi.json exposes the API contract.

## Docker and hosted deployment

Use a PostgreSQL connection URL from a database you control; put secrets into the hosting
provider's secret environment settings, not a repository. Docker Compose consumes your
external database URL and binds local development to loopback only:

```sh
docker compose up --build
```

Generate bootstrap token privately with
`python -c 'import secrets; print(secrets.token_urlsafe(32))'`, store it securely, then
set PRAETOR_BOOTSTRAP_ORG to a short opaque organization identifier and
PRAETOR_BOOTSTRAP_TOKEN to that token. Startup only applies those values when the
database has no organizations. Clear bootstrap secrets from the host after successful
initialization; restarting or setting a new value does not reauthorize a revoked token.
Additional organizations use the trusted operator CLI, not a public enrollment endpoint.

The Render blueprint uses a free Docker web service with external PostgreSQL, e.g. an
owner-configured Neon project. Use verified TLS in the DB URI (sslmode=verify-full&sslrootcert=system), set the three secret values during
deployment, allow only intended testers, confirm /health and /api/v1/me with their
credentials, then test a synthetic review and export. Free hosting can sleep and has
limited capacity. The service's public root and health report no tenant data. This is
not a production hosting recommendation. Confirm provider costs and limitations before
creating resources. No account or host has been automatically provisioned.

The service root now serves the same-origin authenticated workspace, including saved review history, independent decisions, evidence export, and administrator member management. The login view contains no private data. Credentials are kept in the current tab memory, not persistent storage, cookies, or URL parameters; reload/sign-out clears the session. The public static demo remains separate and cannot access private records. Browser tests exercise real HTTP requests and tenant separation using generated throwaway credentials.

For personal noncommercial free-tier alternate hosting, see [Vercel Hobby setup](vercel.md).

## Public service-health context

Authenticated users can read shared public status snapshots in the workspace.
Reviewers and administrators can request one refresh per source every 120 seconds
(service-wide, across organizations). No arbitrary URLs, headers, cloud account,
resource enumeration or credentials are accepted. The request is read-only,
fixed HTTPS with redirects rejected, bounded response size (128 KiB) and
five-second I/O timeout. A failed fetch preserves the last successful snapshot
and records the sanitized failure and latest retrieval time; absence of public
data does not establish service availability. The database retains the 50 most
recent attempts per provider plus the latest successful attempt if older.
No requesting member or organization ID is retained alongside public snapshots.

- [Azure public RSS](https://learn.microsoft.com/en-us/azure/service-health/azure-status-overview):
  feed item count, source build timestamp and latest item time only.
  An empty feed does not establish all Azure regions or subscriptions are healthy.
- [GitHub Status](https://www.githubstatus.com/api): developer-platform
  overall indicator and source update time; a dependency signal, not a cloud
  account status or repository check.

Endpoints: GET /api/v1/service-health and POST /api/v1/service-health/{provider}/refresh
with an empty JSON object (reviewer/admin only). CI uses deterministic stub transport
with real parsing, persistence and browser workflows, not live-provider availability.
Live status can be unavailable from some execution networks; the UI reports that
rather than substituting synthetic data for real results.

## Azure retail cost comparator

The authenticated workspace compares the Standard_D2s_v5 hourly base compute
retail price in Central India, East US and West Europe, using the
[official Azure Retail Prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices).
No subscription credentials or account identifiers are accepted. Each request has
a fixed query, one 128 KiB response limit, no redirects and a 12-second read timeout.
Only exact USD hourly consumption meters are accepted; Spot, Low Priority,
Windows, non-primary and tiered meters are excluded. A pagination link or ambiguous
current prices fails closed. Monthly figures assume 730 hours and round to cents;
storage, networking, licensing, taxes, discounts and real usage are excluded.
The result is a separate estimate, not a bill or a substitute for reviewing inputs.

- GET /api/v1/retail-prices: all authenticated roles can read the saved comparison.
- POST /api/v1/retail-prices/{preset}/refresh: reviewer/admin only, empty JSON body.
  Presets: centralindia, eastus, westeurope. Refreshes share the existing
  persistent public-data cache, with one refresh per region per hour globally.
  A failed request retains the last successful quote with its retrieval timestamp;
  no placeholder prices are generated.

The workspace also provides **Download retail quote snapshot** once at least one
region has a successful retrieval. The JSON contains the cached public quote data,
source and retrieval timestamps, latest attempt outcome and comparison as displayed.
Partial or older successful estimates remain clearly distinguishable from a complete
comparison. No workspace credentials or private review records are included. The export
is a planning snapshot, not verified billing data or a signed report.
