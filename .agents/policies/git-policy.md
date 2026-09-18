# AOZ Git & Worktree Policy V1

## Purpose

Protect parallel development, shared components, integration branch, and repository history.

## Branch Model

Feature development occurs on dedicated feature branches and worktrees.

integration/aoz is the integration branch.

Integration workspace is not a normal implementation workspace.

## Worktree Principle

Separate major Worker development where practical.

Examples:

feature/monster-task
feature/quest-task
feature/read-email-task
feature/multi-agent-bootstrap

Each worktree must verify its current branch before modification.

## Integration Workspace

AOZ_INTEGRATION is reserved for integration and regression activities.

Do not perform normal feature implementation there.

## Ownership

Workers modify only files inside approved Task ownership and scope.

Unexpected changed files must be reviewed before commit or integration.

## Shared Components

Shared-locked files require explicit authorization before Worker modification.

Authorization must specify:

Task
file or component
allowed change
constraints

Git Manager verifies authorization before integration.

## Preflight

Before integration verify:

correct source branch
correct worktree
expected changed files
unexpected changed files
shared-lock authorization
DOC_CHECK PASS
APPLICATION_CONTRACT_RESULT PASS when applicable
required tests PASS
no unresolved blocker

## Integration

Normal feature integration target:

integration/aoz

Worker must not merge itself into integration.

AOZ Manager sends INTEGRATION_REQUEST.

Git Manager performs the merge and post-merge regression.

## Production and Release

Production or release merge requires explicit User approval.

## Conflicts

Mechanical conflict with no semantic impact may be resolved only when authority permits.

Any conflict that may alter behavior must return to AOZ Manager and relevant Worker.

Git Manager must not silently redesign business logic.

## Destructive Operations

Require User approval when they risk losing work.

Examples:

force push
hard reset
destructive clean
deleting unverified branches
discarding unknown changes

## Regression Rule

Integration is not complete until required post-merge regression passes.

Regression failure blocks completion.

## Commit Principle

Commits should represent coherent scoped changes.

Do not mix unrelated Worker changes into orchestration or integration commits.

## Documentation and Orchestration

Documentation, policy, Task State, approvals, and orchestration records are version-controlled where designed to be persistent.

Chat history alone is not an auditable Git record.
