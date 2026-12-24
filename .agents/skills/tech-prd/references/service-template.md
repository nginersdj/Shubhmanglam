# <Service name>
Status: DRAFT | READY

1. Purpose, and what is explicitly out of scope
2. Requirements covered (IDs from inventory)
3. Stack: baseline, plus any approved exceptions (decision IDs)
3a. Internal architecture: module and folder tree, key interfaces, provider adapters (follow 01-code-architecture)
3b. Orchestration: flows it coordinates or joins, state it owns, time budget, compensation (follow 02-orchestration)
4. Data: tables or collections with fields, types, constraints, indexes, relations, retention, migrations
5. API: per endpoint, auth and roles, request, response, validation, errors (link the contract file)
6. Logic: for each operation, the steps, which data it reads and writes, transaction boundary, idempotency
7. State machines for anything with a status
8. Events published and consumed, and what happens on duplicate or failure
9. Dependencies, timeouts, retries, fallback when each is down
10. Security and privacy
11. Performance targets, caching, observability
12. Configuration and environment variables
13. Acceptance tests (Given / When / Then), each mapped to a requirement ID
14. Open questions (must be empty for READY)
