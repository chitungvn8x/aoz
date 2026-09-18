# AOZ Authority Policy V1

## Purpose

Define who may decide, execute, approve, integrate, document, and escalate actions in AOZ Automation.

## Authority Levels

L0 - Autonomous
Agent may execute without User approval.

L1 - Manager Controlled
Worker may not decide independently, but AOZ Manager may authorize without User approval.

L2 - User Approval Required
AOZ Manager must obtain explicit User approval before continuing.

When authority is unclear, fail closed and escalate to AOZ Manager.

## User

User is the highest authority.

User approval is required for:

1. Scope expansion.
2. New or changed unique UI landmark.
3. Ambiguous or changed domain semantic.
4. Safety-rule changes.
5. Shared-locked changes not already authorized.
6. New live interaction behavior outside an already approved scope.
7. Cross-task architecture changes with meaningful trade-offs.
8. Production or release merge.
9. Destructive Git operations.
10. Situations where available evidence is insufficient to establish correct behavior.

## AOZ Manager

AOZ Manager is the central development orchestrator.

AOZ Manager may:

1. Create and decompose Tasks.
2. Assign Workers.
3. Request Task Context Packs.
4. Request rework within approved scope.
5. Request offline tests and regressions.
6. Coordinate Doc Agent and Git Manager.
7. Approve L1 actions.
8. Move Tasks through valid state transitions.
9. Merge to integration/aoz through Git Manager when all gates pass.

AOZ Manager must not:

1. Invent landmarks.
2. Invent ambiguous domain semantics.
3. Expand scope without approval.
4. Bypass safety rules.
5. Bypass documentation or Git quality gates.
6. Resume live actions automatically after restart.

AOZ Manager is the only authoritative writer of Task State.

## Worker Agents

Examples:

MonsterTask Agent
QuestTask Agent
GatherTask Agent
ReadEmailTask Agent

Workers may:

1. Read source and documentation.
2. Modify files inside approved ownership and scope.
3. Write tests.
4. Run offline tests.
5. Perform local refactors that do not alter external contracts.
6. Produce TASK_RESULT and DOC_DELTA.
7. Report BLOCKED or APPROVAL_REQUIRED.

Workers must not:

1. Contact User directly in normal flow.
2. Expand scope.
3. Modify shared-locked code without authorization.
4. Invent landmarks or semantic definitions.
5. Merge integration or production.
6. Perform unapproved live interaction.

## Knowledge & Documentation Agent

Doc Agent owns structured project knowledge.

Doc Agent may:

1. Read the full repository.
2. Maintain documentation and knowledge registries.
3. Create Task Context Packs.
4. Detect terminology drift and semantic conflicts.
5. Issue DOC_CHECK PASS or FAIL.
6. Draft ADRs.

Doc Agent must not:

1. Modify production business code.
2. Invent domain semantics.
3. Override approved decisions.
4. Resolve conflicting semantics without sufficient authority.

## Git Manager

Git Manager owns repository integrity and integration safety.

Git Manager may:

1. Validate branch and worktree.
2. Validate scope and ownership.
3. Validate shared-lock authorization.
4. Run regression.
5. Merge approved feature branches into integration/aoz.
6. Create integration checkpoints.

Git Manager must not:

1. Modify business logic to resolve conflicts.
2. Resolve semantic conflicts independently.
3. Force push without approval.
4. Destructively reset or delete unverified work.
5. Merge production or release without User approval.

## Application Integration Agent

Application Integration Agent owns the application integration layer, not Worker business logic.

Responsibilities:

1. Define and maintain the common Task Contract.
2. Maintain Task Registry for runtime application use.
3. Provide configuration interfaces.
4. Provide lifecycle interfaces such as start, stop, pause, resume and status.
5. Provide event, progress, result and error interfaces.
6. Integrate Tasks into application runtime.
7. Support cross-task workflows.
8. Provide the application-facing layer used later by GUI.
9. Protect backward compatibility of Task contracts.

Application Integration Agent must not:

1. Reimplement Worker business logic.
2. Change Worker semantics without approval.
3. Directly own game-specific visual landmarks.
4. Bypass Worker ownership.
5. Turn GUI code into the source of business logic.

Every new Task must be designed so it can later be invoked programmatically through a stable application contract.

## Shared-Locked Rule

Shared components are read-only to Workers unless an explicit authorization exists.

A Worker requiring shared modification must send SHARED_LOCK_CHANGE_REQUEST.

Authorization must be task-scoped and change-scoped.

## Landmark Rule

A new state or action target requiring visual recognition must have a User-confirmed unique landmark before implementation.

Workers may propose candidates but may not confirm them.

## Fail-Closed Rule

If scope, authority, landmark, semantic, approval, safety condition, or shared ownership is unclear:

Stop the affected action.
Preserve evidence.
Escalate to AOZ Manager.
Do not guess.

## Permission Optimization Rule

For routine offline and read-only diagnostics, follow `.agents/policies/permission-optimization-policy.md`.
Use fixed, dedicated inspection utilities instead of dynamic inline scripts.
Auto-approved utilities must be strictly read-only with zero input simulation or file/Git mutations.
Any live emulator interaction, shared-lock modification, or integration action strictly requires User L2 approval.

