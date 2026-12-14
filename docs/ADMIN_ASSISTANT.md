# A+ Solution KI-Assistent

The assistant uses the current JWT session and the existing OpenAI Chat Completions configuration. It can select multiple typed tools in one provider response and make follow-up reads before writing an answer. Django owns authorization, name resolution, calculations, evidence and exports. The provider receives bounded, pseudonymized report projections and must reference server-issued values for numerical claims. The server validates those references and inserts the values after synthesis. The configured business timezone is Europe/Berlin.

Completed turns provide recent questions, report filters and bounded answer snapshots. The assistant can retrieve older owner-scoped context and reopen an earlier report to show records or change its file format. Reopened evidence is read live and carries a new retrieval timestamp. A regenerated answer uses the history before the original question.

## Data sources

| Business question | Authoritative source |
| --- | --- |
| Employment start, workforce and contract history | Employee master-data verification and first accepted attendance, current workforce profiles, and dated signed worker contracts. Current profile targets are separate from historical targets. |
| Overtime and working-time accounts | Monthly WorkingTimeAccountRecord data interpreted with the same payroll workspace calculation and payroll statements. A report distinguishes actual, contractual target, difference, opening carry, monthly movement, latest cumulative balance and explicitly recorded paid hours. |
| Attendance | TimeEntry and shift links. The default includes native approved records and accepted historical imports, with exclusions and provenance. Start-date attribution uses Berlin local dates and elapsed time uses UTC. |
| Dienstplan and operations | Shift and ShiftSlot, including legacy assignments, unfilled slots, staff without assignments, logged schedule changes and plan-versus-actual comparison. |
| Customers and events | Customer organizations and orders, scheduled or actual workers through shift links, and recorded work by customer or structured event number. |
| Absence and leave | Recorded requests with dates and approval status, plus distinct approved days through payroll’s absence summary. The calculation uses the requested range. Administrator access is required for sickness counts. |
| Payroll and planned labor cost | Gross payroll statements and scheduled base labor estimates from planned slots and current configured rates. Administrator access is required. Actual employer expenses attributed to a customer are unavailable in these sources. |

Calendar-month account records are the smallest available account unit. An incomplete boundary month still gives the full stored accounting month. The latest posted balance is a point-in-time amount. The period difference sums comparable closed calendar months only when all requested closed months are recorded and verified. Current-month postings are provisional. A balance carried into an open month does not establish a closing balance for that month. Cross-employee rankings use posted balances at a common closed-month cutoff. Missing or older account evidence can limit coverage. Explicit Lexware paid quantities are distinct from legacy extra hours entered on the account and from totals derived by the payroll workspace. Absence and payroll records can explain known components but do not prove why a balance changed.

Every supported report can be paged and exported as CSV, Excel or PDF using the existing evidence endpoint. Multi-source answers expose the combined evidence and identify the source in exports. Supporting records stay on the application server. Raw notes, medical reasons, contact details, account identifiers, attachments, documents, authentication data and audit payloads are excluded from provider payloads. Pseudonyms are scoped to a single turn. Free text typed by the user is sent after redacting recognized directory names, emails, URLs and recognizable account/token strings. Spelling variants may still pass through for resolution. Individual payroll amounts and sickness counts are inserted from masked references only after synthesis. Provider storage is set to false. Use the existing approved provider processing and retention settings.

## Current apps

The existing routes, NDJSON progress events, final turn, structured report fields and evidence/export formats remain in place. The installed client displays the conversational answer through the existing visible source field. The additive `answer` field carries the same prose for API consumers. General replies use the existing clarification text area. Installed clients display the columns they already know. Additional source, calculation and reconciliation columns are available in exports. Asking for an export sets the preferred format and opens the existing controls. The user still chooses download or share in the app.

## Access and limits

- Administrator access is controlled by the existing assistant setting. Managers can be opted in for operational reporting. The assistant runs in the existing A+ Solution company administration scope. Workers and customer accounts cannot use it, and every conversation, history read and export is owner-scoped.
- Admin-sensitive results and evidence are unavailable after a downgrade to manager, including on regeneration. Customer-portal tokens and the model have no way to grant access. Tools are fixed ORM reads with validated filters. There is no model-facing SQL, generic API, command, credential or write tool. Exports create the response file in memory and do not write business records.
- There is one running chat per user. Existing limits allow ten chat turns, twenty evidence reads and five exports per minute, with a deployment concurrency cap. The agent further limits each turn to five provider requests, seven tool calls and seven data reads, with a context size ceiling and a sixty-second run lease. Reports and PDFs retain row limits and PostgreSQL statements have a timeout. Provider requests already sent can run to their timeout after cancellation.
- Telemetry contains model, tool, status, duration and token usage. The optional price map allows estimation. The conversation remains owner-scoped and can be pruned under the existing retention policy with `python manage.py prune_assistant_history --days 90`.

## Release verification

Run the assistant and payroll regression tests and `python manage.py makemigrations --check --dry-run` against the exact release commit. The upgrade requires no schema migration. Use the guarded immutable backend-only rollout and its readiness checks and rollback. Validate the public route, the authenticated NDJSON conversation and account reads with an authorized production admin. Compare the month-by-month working-time report with the payroll workspace using the same read period and keep personal information out of public CI logs.
