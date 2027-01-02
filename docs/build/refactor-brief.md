# Refactor brief (agreed with the owner, 2027-01-02)

Start with `/change refactor <service>`. Rules: `.agents/skills/change/references/refactor.md` and `lld-rules.md`.

## Agreed
- Refactoring is a type of `/change`: same CHG folders, phases, `/next`, `/autopilot`.
- The current folder structure is kept and improved within it.
- Limits: complexity 10, function 50 lines, file 400 lines.
- One approval for deletions, design and task list; then stop only for real decisions and human checks.
- Locked tests may change how they check, never what requirement they check.
- Order: `media-storage` first (pilot), then one service at a time.

## Wanted later, as behaviour changes of their own (not refactors)
- Remove the `legacy` and `conv_v2` flows and make `goal_guided` the default.
- Keep all three agent-trial modes (shadow, live, lead).
- Keep the ability to add a new flow.

## Open question, to ask before legacy is removed
`goal_guided` and agent trial fall back to fixed steps that legacy also uses (birth details, city, confirm, probing,
reading) when the AI call fails or its reply is rejected. What replaces that safety net? Recommendation: keep those
fixed steps as a shared core and delete only legacy's extras (side-talk, mind pass).
