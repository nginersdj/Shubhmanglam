# Phase P8 — `conversation-brain` Part 3: Multi-Flow Engines

## Scope
- Pluggable conversation flow engines inside `services/conversation-brain/`: `legacy_flow.py` (full 6-stage + Mind Pass empathy/anger 6h team alert + side-talk without losing birth stage), `conv_v2_flow.py` (post-consent/pre-overview with anti-hallucination verification & automatic Legacy fallback on error), `agent_trial_flow.py` (`Shadow`/`Live`/`Lead` modes, `persona_guardrails.py`, `shadow_trial_logs`, Mind Pass fallback), flow routing precedence (`user.flow_override > tester_flow_overrides[tester_group] > default_flow`), `Dockerfile` & Docker Compose wiring.

## Out of Scope
- Core safety/gates (`P6`), billing/reading orchestration (`P7`), WhatsApp channel handling (`P9`).

## Tasks (in order)
1. **3.3** — Legacy, Conversational v2 & Agent Trial / Shadow Flows

## Contracts Used & Produced
- **Used:** `P6`–`P7` `conversation-brain` core, `P2` (`llm`).
- **Produced:** Complete runnable `conversation-brain` container (`:8004`) in `docker-compose.yml`.

## Test Strategy
- **Unit:** Legacy side-talk & Mind Pass empathy/anger cooldown, `conv_v2` exception fallback to Legacy, `agent_trial` Shadow logging without mutating live replies (`conversation-brain#15`, `#17`).
- **Integration:** Full `conversation-brain` regression suite (`#1`–`#25`) against `db_brain` + container health check (`/healthz`, `/readyz`).
- **Human:** None.

## Integration Points with Earlier Phases
- Completes `conversation-brain` (`P6` + `P7` + `P8`) ready to receive turns from `messaging-gateway` (`P9`).

## Done Criteria
- `3.3` committed and `done`.
- `conversation-brain#1` through `#25` all passing; `conversation-brain` container healthy in Docker Compose.
