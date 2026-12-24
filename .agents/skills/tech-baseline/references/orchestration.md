# Orchestration: decide, then write 02-orchestration.md
Decide each:
- Who coordinates each cross-service flow: a central orchestrator, events, or a workflow engine
- Per call: synchronous or asynchronous, and the signal that reports completion
- Where conversation and workflow state lives, and its single owner
- Order and concurrency per user (locks, queues, new input arriving mid-task)
- Holds and compensation: what undoes each step when a later one fails
- Partial success (some of several parts delivered) and unknown outcomes
- Idempotency keys, outbox or equivalent, duplicate signals
- Retry ownership: exactly one layer retries each failure
- Time budgets: for every user-facing flow, a table of worst-case time per step. The sum must fit the deadline.
- Scheduled and delayed jobs, and recovery after a restart
The document must include a diagram and failure table per critical flow.
