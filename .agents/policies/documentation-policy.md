# AOZ Documentation & Knowledge Policy V1

## Purpose

Preserve accurate, traceable project knowledge for humans and Agents.

## Canonical Knowledge Areas

Concepts
States
Actions
Landmarks
Components
Task documentation
Architecture
ADR
Testing and safety policy

## Documentation Root

docs/

The existing doc/ directory is legacy documentation/assets and must remain unchanged unless a separate migration is approved.

Root-level legacy Markdown files remain in place until reviewed.

## Canonical Registries

docs/knowledge/concepts.yaml
docs/knowledge/states.yaml
docs/knowledge/actions.yaml
docs/knowledge/landmarks.yaml
docs/knowledge/components.yaml
docs/knowledge/terminology_aliases.yaml

## Concept Naming

Canonical concept identifiers use UPPER_SNAKE_CASE.

Examples:

MAIN_CITY
RESOURCE_BASE
MONSTER_ACTION_MENU
QUEUE_FULL
HUMAN_ENTRY_WAIT

Code symbols may differ but must be traceable to canonical concepts.

## Concept Status

DRAFT
CONFIRMED
AMBIGUOUS
DEPRECATED
RETIRED

Workers must not create new logic that depends on an AMBIGUOUS concept.

## Evidence Rule

Doc Agent must not invent definitions.

A confirmed concept requires sufficient evidence from sources such as:

approved User decision
accepted ADR
validated behavior
current implementation and tests
Task specification
legacy documentation

Newer approved decisions override conflicting legacy notes.

## States

State documentation should define:

semantic meaning
owner
required landmarks
valid predecessor states
possible next states
false-positive constraints
implementation symbols where appropriate

## Actions

Action documentation should define:

semantic meaning
valid source states
expected transition
interaction type
safety classification
owner
implementation symbols

## Landmarks

A landmark must have its own canonical ID.

A visual candidate does not become confirmed simply because an image template exists.

Lifecycle:

PROPOSED
USER_CONFIRMED
IMPLEMENTED
VALIDATED
DEPRECATED

## Components

Shared components must record:

files
owner
consumers
shared-lock policy

## ADR

Architecture Decision Records are required for long-lived architectural or semantic decisions.

ADR history must not be deleted when a decision changes.

Use superseding ADRs instead.

## Task Context Pack

Before implementation, Doc Agent prepares a focused Context Pack containing relevant:

concepts
states
actions
landmarks
owned files
shared components
ADRs
safety rules
constraints
known conflicts
open questions

Do not dump the entire documentation set into Worker context.

## DOC_DELTA

Workers must report relevant documentation impact.

Doc Agent verifies actual code diff before updating knowledge.

## DOC_CHECK PASS

Requires:

no unresolved terminology conflict
no undocumented semantic change
new states registered
new actions registered
confirmed landmarks registered
relevant Task docs updated
required ADR present
code references valid
no unresolved documentation conflict

## Traceability

Doc Agent should support tracing:

Concept
-> State
-> Action
-> Task
-> Component
-> Code Symbol
-> Test
-> ADR

## Application Integration Knowledge

Documentation must also record the application-facing contract of Tasks where applicable:

configuration
start/stop lifecycle
pause/resume when supported
status
events
results
errors
dependencies

This supports future GUI and application integration.

## Documentation Quality Principle

Code explains how.

Documentation explains what and why.

ADR explains why a decision was chosen.

Knowledge registries define canonical terminology.
