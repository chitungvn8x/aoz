# AOZ Automation System Architecture

Status: DRAFT

This document describes verified system architecture only.

Unverified architecture must remain explicitly marked as pending.

## 1. Development Orchestration Architecture

The approved development control model is:

User
-> AOZ Manager
-> specialized Agents
-> quality gates
-> integration/aoz

Specialized Agents include:

1. Knowledge & Documentation Agent.
2. Git Manager.
3. Application Integration Agent.
4. Domain Worker Agents.

## 2. Runtime Application Architecture

Target direction:

GUI
-> Application Integration Layer
-> Task Contract
-> Domain Tasks
-> shared runtime components

Detailed contracts are not yet defined.

## 3. Task Isolation

Domain Tasks should own their business logic and remain independently testable.

Tasks must not place their business logic in GUI code.

## 4. Application Integration Layer

The Application Integration Agent will eventually own:

1. Runtime Task Registry.
2. Common Task Contract.
3. Configuration interfaces.
4. Lifecycle interfaces.
5. Status reporting.
6. Event reporting.
7. Result and error interfaces.
8. Cross-Task workflow composition.
9. GUI-facing integration.

This layer does not own Task-specific business logic.

## 5. Shared Components

Pending knowledge bootstrap.

Canonical component information belongs in:

`docs/knowledge/components.yaml`

## 6. State and Action Model

Pending knowledge bootstrap.

Canonical state and action information belongs in:

`docs/knowledge/states.yaml`

`docs/knowledge/actions.yaml`

## 7. Visual Landmark Model

Pending knowledge bootstrap.

Canonical landmark information belongs in:

`docs/knowledge/landmarks.yaml`

## 8. Safety Architecture

Live interaction is governed by:

`.agents/policies/live-test-policy.md`

## 9. Git Architecture

Parallel development and integration are governed by:

`.agents/policies/git-policy.md`

## 10. Architecture Decisions

Long-lived architectural decisions will be recorded under:

`docs/adr/`
