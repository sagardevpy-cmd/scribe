# TradeScribe project instructions

Read CLAUDE.md, docs/plan/README.md and the current slice specification before making changes.
The application has exactly five delivery slices. Keep the frontend and backend in this repository.
The implementation branch is feat-scribe-system. Do not develop on main.
Preserve existing work. Do not reset, force-push, bypass permission checks or modify global configuration.

The primary implementation agent owns integration, migrations, tests and release evidence. Delegate bounded tasks to sub-agents with explicit file ownership, dependencies and acceptance criteria. A sub-agent's completion message is not proof that integration passes.

All financial writes require the shared server-side draft and confirmation controller. Models can query and propose; they cannot post money, select authority or execute arbitrary SQL.
Use PostgreSQL, exact arithmetic, balanced journals, business isolation and current permission checks.
Never replace PostgreSQL tests with SQLite tests for row locks, RLS or accounting invariants.
Live-provider and real-speaker evidence must remain distinct from samples and mocks.

Do not put credentials or real customer records in source control. Keep project authorship under the repository's configured user and Team Dhwani. Do not add automated authorship credits or co-author trailers.
