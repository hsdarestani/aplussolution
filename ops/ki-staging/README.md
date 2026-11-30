# KI-Assistent staging QA

The existing STRATO staging edge and staging Postgres cluster are reused. The QA app points to a dedicated synthetic database on that cluster. The original staging database stays available for rollback. The synthetic database applies all schema migrations, including 0063 and 0064. Production-specific data operations are omitted on QA bootstrap. Production app configuration and database are outside the staging deployment.

The staging deployment consumes the separate Actions secret `STAGING_OPENAI_API_KEY`. It is applied to the staging server only. The test clients have separate package and bundle identifiers, staging API and health routing, and native push registration disabled. No provider credentials go inside the app or its download.

The temporary QA admin has application admin privileges on synthetic data only. It has no Django staff or superuser privileges. Staging API access expires seven days after provisioning. The operator receives the QA password through the encrypted handoff. For rollback, start the prior backend and frontend services from the original staging Compose definition, with `--no-deps --no-build`. The original Caddy routes, database and Redis services are reused without a production proxy reload.
