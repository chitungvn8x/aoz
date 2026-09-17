# AOZ Global Task State Policy V1

## Purpose

Task State is the authoritative orchestration state.

Conversation history is not the source of truth.

## Primary States

NEW
CONTEXT_PENDING
CONTEXT_READY
READY_FOR_IMPLEMENTATION
IMPLEMENTING
VALIDATING
DOC_REVIEW
APPLICATION_REVIEW
GIT_PREFLIGHT
READY_FOR_INTEGRATION
INTEGRATING
COMPLETE

## Special States

WAITING_APPROVAL
WAITING_LANDMARK
WAITING_USER_ENTRY
BLOCKED
FAILED
ABORTED
CANCELLED

## Normal Lifecycle

NEW
-> CONTEXT_PENDING
-> CONTEXT_READY
-> READY_FOR_IMPLEMENTATION
-> IMPLEMENTING
-> VALIDATING
-> DOC_REVIEW
-> APPLICATION_REVIEW when application contract is affected
-> GIT_PREFLIGHT
-> READY_FOR_INTEGRATION
-> INTEGRATING
-> COMPLETE

APPLICATION_REVIEW may be skipped when no application-facing contract is affected.

## Single Writer Rule

AOZ Manager is the only authoritative writer of Task State.

Other Agents emit messages and events.

They must not independently change authoritative Task State.

## WAITING_APPROVAL

Must persist:

approval_id
approval_type
scope
requested_by
requested_at
status
resume_state

No blocked action may continue until approval is granted.

## WAITING_LANDMARK

No detector or action depending on the unresolved landmark may be implemented.

After confirmation:

record landmark
notify Doc Agent
resume from recorded state

## WAITING_USER_ENTRY

Used for controlled live validation.

While waiting:

no click
no ESC
no key
no swipe
no Android shell action
no automatic game navigation

Fresh state verification is required before continuing.

## BLOCKED

A blocker record must contain:

blocker_id
type
owner
description
required_resolution
resume_state

Examples:

MISSING_CONTEXT
SEMANTIC_CONFLICT
MISSING_DEPENDENCY
SHARED_LOCK_NOT_AUTHORIZED
TEST_FAILURE
DOC_CONFLICT
GIT_CONFLICT
APPLICATION_CONTRACT_CONFLICT
ENVIRONMENT_FAILURE

## COMPLETE Conditions

Task may become COMPLETE only when all applicable gates pass:

implementation PASS
required tests PASS
DOC_CHECK PASS
APPLICATION_CONTRACT_RESULT PASS when applicable
GIT preflight PASS
integration PASS
post-merge regression PASS
no pending approval
no unresolved blocker

Only AOZ Manager may declare COMPLETE.

## Restart Rule

After Agent or IDE restart:

load Task Registry
load Task State
validate approvals
validate blockers
validate current repository state

Do not automatically resume live actions.

If state and repository disagree:

move Task to BLOCKED.

## Reopen Rule

A completed Task should not normally be mutated.

Create a new Task referencing the completed Task for new bugs or changes.

## Audit Rule

Every transition must record:

from
to
timestamp
actor
reason
trigger message id

History is append-only.
