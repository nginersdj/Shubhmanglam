# Phase P2 — `llm` Service & Offline Eval CLI

## Scope
- Complete `services/llm/` (`:8003`, `db_llm`): Alembic migrations, Fernet-encrypted API key store, 5 provider adapters (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`) + `FakeProviderAdapter`, `POST /v1/generate` (Live/Offline chains, structured JSON cleanup/retry, empty-response retry, prompt reuse), circuit breaker (3 failures → 60s w/ atomic `HALF_OPEN` lease), daily/monthly budgets (75%/90% alerts + hard stop), 24h `KeyValueStore` cache + 15m cleanup worker, PII-zero usage logs, `/v1/admin/*` + 3-level kill switches, `Dockerfile` & Docker Compose wiring.
- Minimal `tools/eval-cli` calling `POST /v1/generate` (`task_type="evaluation"`, `execution_mode="Offline"`).

## Out of Scope
- Streaming, tool calling, multimodal/audio inputs, embeddings, conversation persona/astrology rules.

## Tasks (in order)
1. **1.3a** — `llm` Schema, Fernet Keys, 5 Provider Adapters & Core Generation
2. **1.3b** — `llm` Failover, Circuit Breaker, Budgets, 24h Cache, Admin & 15m Worker
3. **1.4** — `tools/eval-cli` Offline Evaluation CLI

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`).
- **Produced:** `docs/tech/contracts/api/llm.yaml` (`POST /v1/generate`, `/v1/admin/*`, `/healthz`, `/readyz`).

## Test Strategy
- **Unit:** Structured output cleanup, budget threshold math, circuit-breaker transitions, Fernet encryption, PII-zero log assertions (`AT-LLM-01`–`AT-LLM-13` with `FakeProviderAdapter`).
- **Contract:** Exact 7-status vocabulary and `ErrorEnvelope` mapping against `llm.yaml`.
- **Integration:** Real Postgres (`db_llm`) + `eval-cli` E2E against `llm` container (`AT-LLM-03`).
- **Human:** Optional live provider key smoke test outside automated CI.

## Integration Points with Earlier Phases
- Uses `P0` Postgres `db_llm` and `libs/shared/` (`KeyValueStore`, `RuntimeConfigStore`, `AlertSink`, auth).

## Done Criteria
- `1.3a`, `1.3b`, `1.4` committed and `done`.
- `AT-LLM-01` through `AT-LLM-13` passing; zero raw prompt/output text in usage logs; `llm` container healthy in Docker Compose.
