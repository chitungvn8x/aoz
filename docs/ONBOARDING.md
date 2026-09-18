# AOZ Automation Onboarding

Status: DRAFT

This document will become the primary human entry point for developers joining the AOZ Automation project.

## 1. Project Purpose

Pending knowledge bootstrap.

## 2. System Architecture

See `SYSTEM_ARCHITECTURE.md`.

## 3. Development Model

AOZ uses a multi-agent development model consisting of:

1. AOZ Manager.
2. Knowledge & Documentation Agent.
3. Git Manager.
4. Application Integration Agent.
5. Domain Worker Agents.

Detailed responsibilities are defined under `.agents/policies/`.

## 4. Major Task Subsystems

Pending knowledge bootstrap.

Expected current areas include Worker-owned Task subsystems, but this document must not define their semantics until verified from current code and approved project knowledge.

## 5. Canonical Terminology

See `docs/knowledge/concepts.yaml`.

## 6. States and Actions

See:

`docs/knowledge/states.yaml`

`docs/knowledge/actions.yaml`

## 7. UI Landmarks

See `docs/knowledge/landmarks.yaml`.

A visual landmark must not be treated as confirmed solely because a template asset exists.

## 8. Shared Components

See `docs/knowledge/components.yaml`.

## 9. Live Test Safety

See `.agents/policies/live-test-policy.md`.

## 10. Git and Worktree Model

See `.agents/policies/git-policy.md`.

## 11. Adding a New Task

Pending Application Integration and Manager bootstrap.

New Tasks must ultimately support programmatic invocation through a stable application-facing contract so they can be integrated into the future AOZ GUI/application.

## 12. Legacy Documentation

The existing `/doc` directory and root-level Markdown documents are legacy sources.

They remain unchanged until reviewed.

Legacy documentation must not automatically override newer approved decisions.
