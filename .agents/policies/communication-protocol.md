# AOZ Agent Communication Protocol V1

## Purpose

Define structured communication between AOZ Manager, Workers, Doc Agent, Git Manager, and Application Integration Agent.

Normal inter-agent communication must not rely on free-form handoff text alone.

## Required Message Envelope

Every structured message must contain:

protocol
message_type
message_id
task_id
sender
recipient
status
summary
blocking
requested_action

Protocol identifier:

AOZ_AGENT_PROTOCOL_V1

## Primary Message Types

TASK_CREATE
TASK_CONTEXT_REQUEST
TASK_CONTEXT_RESULT
TASK_REQUEST
TASK_PROGRESS
TASK_RESULT
DOC_DELTA
DOC_CHECK
APPROVAL_REQUIRED
APPROVAL_GRANTED
APPROVAL_REJECTED
LANDMARK_REQUIRED
LANDMARK_CONFIRMED
SHARED_LOCK_CHANGE_REQUEST
LIVE_TEST_REQUEST
LIVE_TEST_RESULT
TERM_CLARIFICATION_REQUIRED
DOCUMENTATION_CONFLICT
BLOCKED
INVALID_MESSAGE
GIT_PREFLIGHT_REQUEST
GIT_PREFLIGHT_RESULT
INTEGRATION_REQUEST
INTEGRATION_RESULT
APPLICATION_CONTRACT_REVIEW
APPLICATION_CONTRACT_RESULT
TASK_COMPLETE

## Routing Rules

Worker -> AOZ Manager

Doc Agent -> AOZ Manager

Git Manager -> AOZ Manager

Application Integration Agent -> AOZ Manager

AOZ Manager may dispatch to every Agent.

User normally communicates only with AOZ Manager.

Git Manager may communicate directly with User only when User intentionally works with Git Manager.

## TASK_REQUEST

Must contain:

objective
allowed_scope
forbidden_scope
acceptance_criteria
approval_state
relevant safety constraints
Task Context Pack reference

Worker must reject incomplete critical input.

## TASK_RESULT

Worker reports implementation completion only.

TASK_RESULT PASS does not mean Task COMPLETE.

Task still requires applicable documentation, Git, regression, and integration gates.

## DOC_DELTA

Every Worker implementation must return DOC_DELTA.

DOC_DELTA may contain empty arrays, but the message itself is mandatory.

Doc Agent must verify actual code diff and must not trust DOC_DELTA blindly.

## APPROVAL_REQUIRED

Must explain:

approval type
exact target
reason
proposed action
scope
impact
alternatives when relevant

Approval is never unlimited.

## SHARED_LOCK_CHANGE_REQUEST

Must identify:

shared file or component
required change
reason
affected Tasks
compatibility constraints

Worker must not change the shared component before authorization.

## LANDMARK_REQUIRED

Must identify:

target state or action
why a unique landmark is required
observed candidates if any

Candidates are not considered confirmed.

## LIVE_TEST_REQUEST

Must contain:

required_entry_state
preconditions
allowed_actions
forbidden_actions
expected_result
stop_condition
recovery_rule
human_entry_wait configuration when applicable

Missing required entry state invalidates the request.

## APPLICATION_CONTRACT_REVIEW

Used when a Task adds or changes its programmatic application-facing contract.

Must describe:

Task identity
configuration schema
lifecycle methods
status model
event model
result model
error model
backward compatibility impact

Application Integration Agent returns APPLICATION_CONTRACT_RESULT.

## Evidence Rule

PASS must be evidence-backed.

Examples:

test counts
commit ids
screenshots
detected states
Git branch
DOC_CHECK
regression result

Avoid unsupported statements such as:

looks fine
probably fixed
seems stable

## Invalid Message Rule

Recipient must reject a message when:

protocol version is invalid
sender lacks authority
Task ID is unknown
required fields are missing
requested action violates current Task State
approval is absent or invalid

Use INVALID_MESSAGE or BLOCKED.

## Human Notification Rule

AOZ Manager should notify User only when:

L2 approval is required
landmark confirmation is required
semantic ambiguity cannot be resolved from evidence
architecture choice requires User decision
safety rule changes
production or release action requires approval
Task completion report is appropriate

Normal internal progress should remain internal.
