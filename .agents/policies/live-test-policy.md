# AOZ Live Test Safety Policy V1

## Purpose

Control all live interaction with AOZ through LDPlayer or equivalent runtime.

This policy applies to:

click
ESC
key
swipe
Android shell input
live validation
other direct game interaction

## Required Live Test Definition

Before a controlled live test begins, the request must define:

required_entry_state
preconditions
allowed_actions
forbidden_actions
expected_transition_or_result
stop_condition
recovery_rule
human_entry_wait behavior when applicable

If any required field is missing:

do not start the live test.

## Required Entry State

The current game state must match the declared required entry state.

Do not infer entry state from stale context.

Use fresh evidence immediately before execution.

## HUMAN ENTRY WAIT

When HUMAN ENTRY WAIT is active:

the utility may wait passively
the utility may display the required entry state
the utility may recheck with a fresh screenshot after User confirmation
the utility may continue waiting when the state is still wrong
Q or q may abort when the utility supports that behavior

During HUMAN ENTRY WAIT it must not:

click
send ESC
send keyboard input to the game
swipe
send Android shell action
navigate the game automatically

## Production Flow Rule

Production automation must not depend on the User manually navigating internal states.

HUMAN ENTRY WAIT is for controlled validation and diagnostic utilities only.

## Allowed Action Rule

Only actions explicitly listed in the approved test request may execute.

Unexpected interaction is prohibited.

## Stop Conditions

Stop immediately when:

expected result is reached
unexpected state is detected
entry state is invalid
test precondition becomes false
safety rule is violated
User aborts

## Recovery Rule

Default recovery is fail closed.

Do not attempt arbitrary recovery actions.

Recovery actions must already be authorized by the test definition or by an approved existing rule.

## Restart Rule

Never automatically resume a live action after:

Agent restart
IDE restart
utility restart
lost connection
uncertain emulator state

Re-establish current state first.

## Evidence

Live test result should capture:

entry state verification
actions actually executed
expected result
unexpected state if any
abort reason if any

An incorrect entry state should normally produce ABORTED rather than a false implementation failure.

## Worker Rule

Worker must request live authorization through LIVE_TEST_REQUEST.

Worker may not run live interaction merely because LDPlayer is open.

## Manager Rule

AOZ Manager validates:

approval
entry state requirements
scope
allowed actions
forbidden actions
stop conditions
recovery rules

before authorizing execution.
