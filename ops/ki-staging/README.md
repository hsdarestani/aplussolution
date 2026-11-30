# KI-Assistent staging QA

The existing STRATO staging edge and staging Postgres cluster are reused. The QA app points to a dedicated synthetic database on that cluster. The original staging database stays available for rollback. The synthetic database applies all schema migrations, including 0063 and 0064. Production-specific data operations are omitted on QA bootstrap. Production app configuration and database are outside the staging deployment.

The staging deployment consumes the separate Actions secret `STAGING_OPENAI_API_KEY`. It is applied to the staging server only. The staging operator can also enable explicitly authorized reuse of the running production backend’s OpenAI credential with the separate provider workflow. This shares the OpenAI project quota and billing. The staging deployment connects to its own database and does not change the production deployment. The test clients have separate package and bundle identifiers, staging API and health routing, and native push registration disabled. No provider credentials go inside the app or its download.

The temporary QA admin has application admin privileges on synthetic data only. It has no Django staff or superuser privileges. Staging API access expires seven days after provisioning. The operator receives the QA password through the encrypted handoff. For rollback, start the prior backend and frontend services from the original staging Compose definition, with `--no-deps --no-build`. The original Caddy routes, database and Redis services are reused without a production proxy reload.

## Manual QA

Use [the staging web app](https://staging.app.aplus-solution.de/) or install the staging package from the [native build run](https://github.com/hsdarestani/aplussolution/actions/runs/46420453479). For Appetize, import the provided ZIP containing the complete unsigned ARM64 iOS Simulator App.app. Use the temporary staging credentials delivered separately and open **KI-Assistent** from the bottom navigation.

| Question | Expected result |
| --- | --- |
| Wie viele Schichten, Arbeitstage und Nettoarbeitsstunden hatte Dana Fixture vom 01.01.2026 bis zum 30.06.2026? | 3 shifts, 2 working days, 10 h 45 min net |
| Und pro Monat? | January 2 shifts, 1 working day, 6 h 15 min net. February 1 shift, 1 working day, 4 h 30 min net. Ask directly after the first question. |
| Across the whole year 2026, list Dana Fixture’s worked shifts, distinct workdays and net working hours by year. | 5 shifts, 4 working days, 19 h 45 min net |
| How many shifts and net hours did Dana Fixture work as SL since July 2026, excluding SK? | 1 SL shift, 5 h 30 min net |
| Dana Fixture از 2026-07-01 تا 2026-07-31 چند شیفت SK و چند ساعت کار خالص داشته است؟ | 1 SK shift, 3 h 30 min net |

The [live staging API run](https://github.com/hsdarestani/aplussolution/actions/runs/46421375421) verified those five questions with `gpt-4o-mini`, PDF, Excel and CSV response integrity, conversational history, cancellation, an invalid export request, worker-role rejection and estimated-cost telemetry.

## Production release

The reviewed assistant remains in draft PR #249. Keep staging-only settings, credentials, workflows and bundle identity on the staging track. For the later production release, follow [the reviewed release runbook](../../docs/ADMIN_ASSISTANT.md). Use the reviewed production SHA and production identifier in Publisher after the separate release approval.
