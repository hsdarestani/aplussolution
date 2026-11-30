# A+ Solution KI-Assistent

## Architecture

The same Ionic view serves desktop web, mobile web, iOS and Android. The app obtains availability from `GET /api/assistant/status/`. The desktop sidebar and mobile bottom navigation expose the feature only when the server enables it for the signed-in role. Existing navigation remains available from the same tabs and the Mehr menu.

The API uses the current Django REST Framework JWT authentication and OpenAI Chat Completions configuration. OpenAI receives the latest question and the preceding question and typed intent when needed. It returns one function invocation from a strict JSON Schema registry. No database results, internal identifiers, payroll documents or database connection details are sent to the model. Django resolves names, runs a bounded report and returns server-computed values. The UI renders German, English or Persian from the typed answer. NDJSON streams the interpretation and reporting phases followed by the verified result. Stop cancels delivery of an in-flight answer. A provider request already dispatched can still run to its timeout.

## Sources and reporting rules

| Tool | Source and result |
| --- | --- |
| `employee_work` | `TimeEntry`, `WorkerProfile` and linked `Shift`. Per-worker or comparative summaries, individual records, role, customer and event filters, month and year totals, gross, pause and net minutes, average net per distinct workday. |
| `employee_dates` | `EmployeeMasterData` and the earliest accepted closed `TimeEntry`. Employment start and first recorded work are separate, with the verification status of the employment date. |
| `employee_balances` | `WorkingTimeAccountRecord` through the existing payroll workspace interpretation. Returns monthly actual, target, difference and carried balance where available. Historical target/difference are withheld when the existing service flags the target as unverified. |
| `schedule` | `Shift` and current `ShiftSlot` assignments, with explicit status filters and a legacy fallback for shifts with no slots. |
| `open_shifts` | Published/confirmed schedule slots with open status and no assigned worker. |
| `employees_without_shift` | Active workforce and overlapping published/confirmed/completed assignments for the selected Berlin dates, including overnight overlaps. Availability is a separate concept. |
| `planned_actual` | Assigned planned minutes and accepted actual minutes, presented separately with underlying schedule and time records. |
| `changed_shifts` | Selected `AuditLog` shift-card and assignment events, with current shift metadata where the shift still exists. It covers logged operations and does not reconstruct previous shift values from current metadata. |
| `customer_work`, `event_work` | Linked accepted attendance aggregated by customer or structured event number and ordered by recorded net time. Unlinked entries are flagged. |

Actual records are grouped by the Europe/Berlin date of clock-in, planned records by shift start date, and changes by event logging date. Date range endpoints are inclusive. The backend resolves explicit Gregorian date ranges, since-month expressions, last month, next week and next weekdays in German, English and Persian before running the report. Overnight duration is attributed to the start date and elapsed time uses UTC, including daylight-saving transitions. Start-date attribution makes successive day, month and year totals non-overlapping.

The default actual report includes completed native approved entries and accepted historical When I Work imports, consistent with the existing attendance reporting policy. It exposes the original approval flag and import provenance independently. Each worker/linked shift counts once. Each worker/local calendar date counts once. Unlinked records contribute to recorded workdays and hours but cannot establish a shift count or role. Missing, overlapping, cancelled-linked and pending evidence are surfaced explicitly. SL is Serviceleitung and SK is Servicekraft, with the aliases maintained by workforce scope. The unknown role is not reclassified from notes.

Attendance measures reflect the persisted time evidence. Overlapping entries remain included with a visible warning. An absent pause on an unlinked entry is flagged. A linked entry uses the established planned-pause fallback when its own break field is absent. Payroll currency, invoices, full availability, external historical systems and operational mutations have no assistant tool.

## Access and data handling

- Enable the feature in **Einstellungen → KI-Assistent · Verwaltung**. Administration can opt in Disposition, which already has company-wide workforce scope. Workers and customer portal users cannot execute any assistant report, even with a direct URL.
- Every conversation, turn, cancellation and evidence request is owner-scoped. Operational queries run inside the existing company administration scope. Customer records are reached through authorized admin reporting, not through customer portal tokens.
- Each turn selects one allowlisted, validated tool. No prompt can supply SQL, database IDs, an upstream endpoint or an operational write instruction. Raw shift notes, private contact data, payroll amounts, GPS data, audit payloads and attachments are excluded.
- Responses and exports use private, no-store cache controls. Chat stores only owner-scoped questions and bounded result snapshots. Opening records or exporting reruns the same filters against current data and provides the new read timestamp. There is no shared result cache.
- Each user can have one running chat, send up to ten chat requests per minute, inspect evidence up to twenty times per minute and export up to five times per minute. Total streaming concurrency defaults to one on the current two-worker blue-green topology and can be adjusted using `ADMIN_ASSISTANT_CONCURRENT_CHATS` after capacity testing. Reports are limited to 25,000 input rows, PDF to 1,500 detail rows and evidence pages to 50 rows. PostgreSQL reporting statements have a five-second timeout. The provider has bounded connect and read timeouts.
- Telemetry stores model, tool, status, timings and token counts without conversation text or results. Optional `ADMIN_ASSISTANT_PRICES` maps model names to input and output USD per million tokens. Optionally add permitted model IDs through `ADMIN_ASSISTANT_MODELS`. Reuse `OPENAI_API_KEY`, `OPENAI_MODEL` and provider timeout configuration. Set allowed model and provider processing terms before enabling use with employees.
- Schedule `python manage.py prune_assistant_history --days 90` under the company's approved retention policy. Test with `--dry-run`. The command only touches assistant history and telemetry tables.

## Verification and release

1. Run the PR validation and Browser E2E workflows against the exact review head. Targeted backend suite: `pytest --nomigrations tests/test_admin_assistant.py`. Targeted UI suite: `npm run test:e2e -- admin-assistant.spec.ts`. The normal shared client production build is `npm run build` from `frontend/`.
2. Deploy the reviewed SHA to the isolated A+ Solution staging stack using its staging-specific compose, app identity and API target. Its historical staging branch is separate from main and its legacy workflow is branch-specific. Carry the staging configuration onto a test candidate and use an approved staging release route. The production blue-green compose points to the production database and cannot serve as isolated staging.
3. Apply the additive migrations to the staging database through the standard Django migration operator. `0063_assistant_reporting` creates assistant configuration, history and telemetry tables. `0064_assistant_time_indexes` adds clock-in and worker/clock-in indexes. Confirm `python manage.py migrate --check` before starting the new backend. Validate index build timing on a representative copy before scheduling production migration.
4. Configure the existing provider for staging, enable the assistant for an admin, and compare annual, H1 2026, SL-only, employment date, working-day and average-hour reports against authoritative attendance and schedule evidence using an approved read-only connection. Include a duplicate-name and an overnight/double-shift case. Verify no employee records appear in CI artifacts. Exercise NDJSON through the real Caddy/Cloudflare route, cancellation, tenant/customer denial, and a provider timeout. Validate PDF, Excel and CSV on both devices.
5. Once staging and real-data checks pass, use the approved immutable-image build workflow with `BUILD_ONLY` for the reviewed merge SHA. Apply the reviewed schema migrations on the single writable production primary in an approved release window before blue-green staging. Follow [the blue-green runbook](../deploy/bluegreen/README.md) for preflight, stage, cutover, health/proxy verification and rollback. Confirm the release still starts disabled, then enable it for the intended roles after smoke tests. Keep the rollout reversible through the flag and existing image rollback.
6. In the later authorized Publisher session, select **A+ Solution** with bundle/package ID `de.aplussolution.workforce`. Use the exact reviewed SHA and a new approved version/build number. Use [the existing Publisher build configuration](PUBLISHER_BUILD_CONFIG.md), `bash frontend/scripts/build-publisher-android.sh` for the signed AAB and `bash frontend/scripts/build-publisher-ios.sh` for the signed IPA. Validate both artifacts against a synthetic admin and the intended service target before authorizing any store submission. No Publisher trigger file is needed for this PR.

## Release notes

**Deutsch** — Der KI-Assistent in A+ Solution beantwortet Fragen zu Dienstplänen, Arbeitszeiten, Kunden und Veranstaltungen. Die Antworten zeigen Zeitraum, Datenquelle und verfügbare Nachweise. Berichte lassen sich als PDF, Excel oder CSV ausgeben. Freigegebene Administrationsrollen öffnen den Assistenten direkt über die Navigation.

**English** — The AI Assistant in A+ Solution answers questions about schedules, recorded work, customers and events. Answers include the reporting period, source and available underlying records. Reports can be exported as PDF, Excel or CSV. Authorized administrative roles can open the assistant directly from navigation.
