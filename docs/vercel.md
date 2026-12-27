# Vercel Hobby deployment (personal demonstration)

PraetorCloud can use Vercel's FastAPI framework preset as an alternate deployment
path to the Docker blueprint. This configuration is provided for a personal,
noncommercial, synthetic portfolio demonstration on Hobby, subject to provider
limits. It does not provision any account, paid resource, or database.

1. In the owner-controlled Neon project, use a dedicated demonstration database.
   From Connect, select the **direct** PostgreSQL connection string. Preserve its
   credentials and host; replace `sslmode=require` with `sslmode=verify-full`
   and append `&sslrootcert=system`. Preserve `channel_binding=require` if
   present. PostgreSQL server certificate and hostname verification are enforced
   in hosted mode. Never paste the database URI into a public repository, chat,
   screenshots, or logs.
2. Import this repository into a personal Vercel Hobby project. Select **FastAPI**,
   root directory **repository root**. Keep build/output/install overrides off.
   The root `main.py` exports the same `controlplane.app` used by Docker;
   root `requirements.txt` declares dependencies; `.python-version` pins 3.12.
   `vercel.json` explicitly includes the three web assets in the function.
3. Configure secret environment variables for the production deployment:
   `DATABASE_URL` (verified TLS direct Neon URI), `PRAETOR_HOSTED=1`,
   and initially `PRAETOR_BOOTSTRAP_ORG` (opaque short identifier) and
   `PRAETOR_BOOTSTRAP_TOKEN` (privately generated random 32-byte URL-safe token).
   Never reuse the same database in preview deployments. Remove bootstrap variables
   after initialization, then redeploy; it is not possible to reset access by
   re-setting bootstrap secrets after an organization exists.
4. Deploy only on Hobby; stop if the host requires a card or a paid tier.
   Open `/health`, verify a 200 response with schema version 2, then visit
   `/` and verify the login page and CSS/JS assets. Check a no-token request to
   `/api/v1/me` returns 401. Sign in with the private bootstrap token and
   create a synthetic review. Issue a separate reviewer token and record a
   decision, then reload and verify that login is cleared and the review persists.
   Remove the bootstrap secret variables after verification.

FastAPI lifespan starts each new function instance. Initialization is idempotent:
DDL and bootstrap transactions use PostgreSQL advisory locks (bounded lock wait)
and bootstrap only inserts the first organization if none already exists.
Each request uses short-lived connections rather than an unbounded process pool.
No persistent files are expected from the function filesystem. The service has
bounded requests and review records, but not production-grade traffic controls or
recovery guarantees. Keep data synthetic; production deployment requires separate
security and operational work. Client-side code never receives DATABASE_URL.

References: [Vercel FastAPI runtime](https://vercel.com/docs/frameworks/backend/fastapi),
[Vercel function configuration](https://vercel.com/docs/project-configuration/vercel-json),
[Neon verified TLS](https://neon.com/docs/connect/connect-securely).
