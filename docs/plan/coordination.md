# Coordination and progress protocol

## Roles

The implementation primary owns task decomposition, interface contracts, integration, test execution, debugging, release evidence and commits.
Use at least three bounded sub-agent assignments across the project: domain/backend, frontend/accessibility and QA/infrastructure. Tasks can run concurrently only after shared contracts are agreed. The primary may also code and test.

The project plan is the standing coordination brief. Do not wait for a separate external chat to approve routine implementation steps or the next slice.

## Task contract

For each assignment record: task ID, slice, owner, prerequisite contracts/commits, owned paths, expected behavior, tests, output artifacts and status.
Avoid concurrent edits of the same migration, generated client, shared schema, lockfile or root Compose file. Give one owner each. Sub-agents return changed paths, tests actually run, failures and remaining risks.
Integrate sequentially. Re-run integration checks; a delegated report is not sufficient.

## Progress files

Update STATUS.md after each gate, credential blocker and meaningful failure. Link detailed evidence from docs/evidence/slice-N.md.
The primary owns STATUS.md and DECISIONS.md. Sub-agents use separate task reports or return their findings to the primary.
Preserve useful decisions and exact commands so a resumed session can continue without rereading an entire transcript.

## Autonomous cycle

Plan tasks -> delegate -> integrate -> run checks -> inspect failures -> repair -> repeat -> record evidence -> commit -> advance to the next slice.
At the end of slice 5 run the full release gate and deploy using available authorized access.
If a required credential is absent, ask once for the exact missing fields and continue independent work. Do not mark blocked integration tests as passed.
Do not modify permission/sandbox rules to overcome a rejected action. Record the action and exact rejection, then request the narrowly necessary user step.

## Commit policy

Keep the integrated result on feat-scribe-system. Use short-lived local worktrees/branches only when isolation helps and the user environment permits them; integrate back before slice completion.
Commit verified milestones with descriptive messages. Exclude credentials, customer recordings, local databases and private account artifacts. Use existing repository identity without automated co-author trailers.
The final push must include the implementation, deployment configuration, reproducible tests and updated evidence. After each verified slice, open and merge a PR into main (D29).
