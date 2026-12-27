# PraetorCloud

**Offline deployment-readiness and FinOps change review.** A cloud engineering review console that answers: what is about to change, what might be charged, what needs human review, and what evidence identifies that decision?

> No cloud credentials or costs are required. This is a working local prototype, not a production authorization system or a live cloud integration.

## Run

Python 3.10+ only, no third-party packages.

```sh
python praetor.py serve
# open http://127.0.0.1:8080
python praetor.py review fixtures/plan.json fixtures/rates.json --budget 100
python -m unittest discover -s tests -v
```

The demo generates $120 in known new monthly charges ($35 instance + $85 database), $35 known removed monthly cost and $85 known net change. Because one deletion and one unestimated update exist, and gross known charges exceed the $100 change budget, the disposition is REVIEW REQUIRED. CLI exits 1 for such a report, 2 for invalid input, 0 for no flags. A reviewer can acknowledge or defer the report and copy the self-attested receipt; it is not a cryptographically authenticated approval or deploy command.

## Architecture
```
Sanitized Terraform plan + static rate table + change budget
                 |
         bounded JSON validation
                 |
       action inventory + cost model
                 |
        review-required policy gates
                 |
      deterministic report hash
           /                 \\
      CLI JSON          local dashboard
                            |
                    reviewer acknowledgement
                    (bound to report digest)
```

## Engineering decisions
* Uses the `resource_changes` subset of Terraform JSON plans. Omit all attributes, provider metadata, addresses or values when preparing sanitized input for this tool; only type and actions inform calculations. Unsupported actions are flagged.
* Rates are explicit per-resource monthly USD assumptions, not provider quotes. Unknown rates and size/configuration changes remain visibly unestimated. Gross new-resource charges are compared conservatively without offsetting deletions. It does not estimate whole-account costs, usage, discounts, region changes, tax or actual billing.
* Hashes use deterministic Python JSON serialization; this is not a signature or standardized cross-language canonicalization. The whole supplied input is hashed, so do not use sensitive plans. Receipt binds to report, not verified identity. 
* HTTP binds localhost only, no persistence, no production login, no scripts or outbound requests; review is manual. Do not expose on the Internet.
* GitHub Actions checks the Python suite. Dockerfile provides a local reproducible runtime, but the app listens on loopback only; use the native Python run command for the dashboard.

## Working walkthrough
1. Show the synthetic plan and rate assumptions; explain limitations of static cost estimation.
2. Generate a review with a $100 gross-change budget. Explain why a net estimate alone would miss the gross spending gate.
3. Show unestimated update and deletion flags. Record a defer/acknowledgement; point to report and receipt digests.
4. Demonstrate unit tests and health endpoint. Explain the production extension: authenticated separate reviewer identity, durable audit store, OIDC-backed CI approval, authoritative billing data and independent deployment service. Those extensions are not implemented.

MIT license. Synthetic fixture data only.

## v0.2: Offline multi-cloud governance review

Run the dashboard at `http://127.0.0.1:8080/posture` or use the CLI:

```sh
python posture.py fixtures/inventory-before.json fixtures/inventory-after.json --budget 100
```

The synthetic walkthrough includes AWS compute, Azure storage, and GCP database
and compute records. The supplied current known estimate is **$140/month** versus
a $100 budget; one estimate is unknown. Two existing records change, two are
added, one is no longer supplied, and three controls require review. A removed
record is not proof of cloud deletion.

Normalized inventory schema: top-level schema_version "1", observed_at UTC
timestamp ending Z, and resources array. Each resource has a unique opaque
local_id (letters/digits/underscore/hyphen only), provider aws/azure/gcp,
kind compute/storage/database, estimated_monthly_usd (nonnegative explicitly
supplied estimate or null), and controls object with exactly owner_assigned,
backup_configured, encryption_documented, logging_documented (true / false /
null). Null means unknown, not a failed control. Original cloud exports must
be sanitized and normalized by the operator; no provider collectors exist.
Reports use opaque hashed evidence IDs, not raw resource identifiers. Hashes do
not authenticate identity. Report findings are governance documentation checks,
not a penetration test, provider verification, or compliance certification.

The output includes interoperable events with schema_version "1", source
"praetor-cloud", stable event_id, observed_at, event_type, severity
(info/low/medium/high), summary, evidence_refs (opaque local IDs only).
Read-only recommendations require human verification. No remediation execution,
rollback, live connectors, multi-user auth, tenant isolation, persistence or
production cloud deployment is implemented. A production design would require
tenant-scoped authenticated data access and authorization, signed approval
records, durable audited storage, and independent human-controlled deployment.
Budget estimates reflect only normalized supplied assumptions and cannot be
reconciled automatically to real bills.

## v0.3: browser console
Open `docs/index.html` from a local static server or the published demo URL once available. This standalone browser console runs the inventory and deployment calculations on supplied sanitized JSON and supports report download. It uses whole cent USD assumptions only, no external requests or telemetry for inventory/plan review, and includes official public AWS/Azure/GCP service-health links. A separate optional refresh makes one read-only request to the fixed official GitHub Status API. It does not fetch AWS/Azure/GCP live provider status; the providers report it with their own timestamps. GitHub Status rollup uses the documented https://www.githubstatus.com/api/v2/status.json endpoint, with explicit retrieval and provider update times, an 8-second timeout, a bounded response and no synthetic fallback. The browser parser follows native JSON semantics (duplicate keys use the last value); use the Python CLI for strict duplicate-key validation and hashed event evidence. The browser console is not a replacement for the Python event contract.

Browser calculation logic can be tested with Node.js: `node tests/browser_logic.js`. Optional local visual smoke test `python tests/browser_smoke.py` requires Playwright, Pillow and a Chromium executable set through CHROMIUM. It captures the bundled synthetic fixtures only; no cloud account is contacted. Visual assets are not bundled unless successfully captured.

### Live console and verified walkthrough

- [Open the hosted browser console](https://harsh-h4x.github.io/demos/praetor/).
- [Successful Chromium UI test and original artifact](https://github.com/harsh-h4x/PraetorCloud/actions/runs/52096316497).

The following actual Chromium captures were generated by the successful test with the bundled synthetic data. The GIF is a sequence of four real UI captures, not a cloud account session. Public service-health links are informational.

![Synthetic governance review result](docs/governance-demo.png)

![Synthetic inventory, plan and public service health flow](docs/workflow-demo.gif)

## Authenticated review service (v1 API)

The separate FastAPI service adds persistent organizations, members, review history and independent review decisions. It accepts normalized inputs only; it never connects to or changes cloud resources. The public browser console remains a synthetic, client-side demonstration. The separately served authenticated workspace at the service root provides the actual persistent review workflow.

**Quick local development** (Python 3.12):

```sh
python -m pip install -r requirements-test.txt
export DATABASE_URL=sqlite:///praetor.db
python controlplane.py provision-org laboratory
# Privately store the one-time random token printed above. Do not paste it in shell history.
uvicorn controlplane:app --host 127.0.0.1 --port 8080 --no-access-log
```

Open http://127.0.0.1:8080/ after starting the service to sign in with the generated token, issue reviewer credentials, submit normalized inputs, record an independent decision, and download evidence. Browser tokens are retained only in tab memory.

See [service setup, roles, deployment and API examples](docs/service.md) and [OpenAPI](docs/openapi.json). The service requires explicit database configuration and provides no default credentials. SQLite is for local development; hosted mode requires PostgreSQL. A free-tier Render deployment blueprint is provided, but no hosted backend URL is asserted until independently verified.

### Authenticated workspace screenshot

![Actual same-origin service viewer showing a saved review and independent approval](docs/authenticated-review.png)

Captured from the [hosted Chromium integration run](https://github.com/harsh-h4x/PraetorCloud/actions/runs/52098824358) using synthetic records and temporary credentials. This is a running service test, not a deployed production instance.

For an alternative personal noncommercial free-tier hosting path, see [Vercel Hobby deployment](docs/vercel.md). Hosted mode requires verified PostgreSQL TLS.

### Public service-health context

The authenticated workspace now retains official Azure public RSS and GitHub developer-platform status summaries, last successful and attempted retrieval timestamps, and bounded manual refresh with provider-wide cooldown. See [service health boundaries](docs/service.md#public-service-health-context). An empty or unavailable public feed does not demonstrate cloud account availability. CI uses deterministic fixtures; no live account access.
