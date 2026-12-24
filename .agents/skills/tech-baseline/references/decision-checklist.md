# Baseline decision checklist
Mark items that don't apply as N/A with a reason; don't silently skip.

1. Shape: microservices vs modular monolith (say honestly if microservices are overkill), monorepo vs polyrepo
2. Frontend: web, mobile, framework, state, UI kit
3. Backend: language, framework (one default; exceptions need their own decision)
4. Data: primary database, per-service database vs schema, cache, search, files, analytics, migrations, multi-tenancy, retention and deletion
5. Communication: sync protocol, message broker, event format, API versioning, gateway
6. Consistency: cross-service transactions, idempotency, retries, timeouts, dead letters
7. Identity: authentication, authorization model, service-to-service auth
8. Conventions: IDs, time and money formats, pagination, error format
9. Operations: hosting, containers, environments, CI/CD, secrets, logs, metrics, tracing, backups and recovery targets
10. Quality: test levels, coverage bar, performance targets, security requirements
11. Third parties: payments, email/SMS, maps, AI and others the PRDs imply
12. Existing system: rewrite, migrate or new build; current platform; data to move
13. Providers: one adapter pattern for every external vendor, fallback order, health checks, cost caps
14. Runtime settings: which values operators change without deploying, where they live, how services reload them
15. Shared status codes: one vocabulary or per service, and how callers map them
16. Internal security: how services authenticate each other, encryption of keys, personal data handling
17. Missing services: any referenced without a PRD
Also work through code-architecture.md and orchestration.md.
