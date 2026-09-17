# ADR-0002: Structured Documentation and Knowledge Registries as a Development Quality Gate

- **ID:** ADR-0002
- **Title:** Structured Documentation and Knowledge Registries as a Development Quality Gate
- **Status:** PROPOSED
- **Date:** 2026-09-17
- **Authors:** aoz-doc-agent
- **Supersedes:** None
- **Superseded By:** None

---

## 1. Context

In complex game automation systems, knowledge drift between codebase realities and developer understanding is a primary source of failure. Previous iterations of the AOZ codebase suffered from:
1. Conflated terminology: `MAIN_CITY` simultaneously referred to a UI screen view and a player account database record, leading to mismatched expectations.
2. Phantom concepts: `RESOURCE_BASE` was referenced extensively in documentation and discussions despite zero occurrences in source code (where `RESOURCE_SEARCH_BASE` is the true symbol).
3. Landmark fragility: Visual templates were introduced without canonical identifiers or tracking of their target states and false-positive constraints.
4. Absence of quality gates: Code changes were merged without verifying whether corresponding state transitions, actions, or landmarks were formally documented.

---

## 2. Decision Candidate

Establish a canonical, machine-readable knowledge registry system under `docs/knowledge/` and mandate it as an enforceable development quality gate:

1. **Structured Canonical Registries:**
   - `concepts.yaml`: Domain and architectural concepts with status (`DRAFT`, `CONFIRMED`, `AMBIGUOUS`, `DEPRECATED`), invariants, and evidence.
   - `states.yaml`: Runtime UI states, detection logic, required landmarks, predecessors, and false-positive constraints.
   - `actions.yaml`: User/agent interactions, expected state transitions, safety classification, and ownership.
   - `landmarks.yaml`: Visual patterns, templates, and UI anchors with formal lifecycle status (`PROPOSED`, `USER_CONFIRMED`, `IMPLEMENTED`, `VALIDATED`, `DEPRECATED`).
   - `components.yaml`: Shared modules, adapters, tasks, consumers, and shared-risk classifications.
   - `terminology_aliases.yaml`: Explicit mappings from legacy or colloquial terms to canonical concepts.

2. **Mandatory Documentation Quality Gate (`DOC_CHECK`):**
   - Before any task implementation begins, `aoz-doc-agent` compiles a focused Task Context Pack from canonical registries.
   - Upon task completion, Workers must submit a `DOC_DELTA` reporting documentation impacts.
   - `aoz-doc-agent` reconciles the `DOC_DELTA` against the actual code diff and issues either `DOC_CHECK PASS` or `DOC_CHECK FAIL`.
   - `Git Manager` is strictly prohibited from merging any feature branch into `integration/aoz` without an approved `DOC_CHECK PASS`.

---

## 3. Evidence / Approved Design Basis

- `.agents/policies/documentation-policy.md` (Sections 1 through 19).
- `.agents/policies/authority-policy.md` (Section on Documentation Quality Principle: Code explains *how*; Documentation explains *what* and *why*).
- Phase 2B/2B.5/2C bootstrap discovery reports demonstrating the necessity of disambiguating concepts and formalizing visual landmarks.

---

## 4. Consequences

### Positive
- Guarantees a single source of truth for all domain concepts, states, and visual anchors.
- Completely prevents phantom terminology, undocumented state additions, and silent semantic drift.
- Accelerates onboarding for both human developers and AI subagents by providing clean, focused Task Context Packs.

### Negative / Trade-offs
- Requires ongoing maintenance overhead by `aoz-doc-agent` for every functional change.
- Stricter pipeline: features cannot be merged rapidly without accompanying documentation synchronization.

---

## 5. Affected Agents

- Doc Agent (`aoz-doc-agent`)
- AOZ Manager
- Git Manager (`aoz-git-manager`)
- All Worker Agents (`aoz-worker-*`)

---

## 6. Affected Tasks or Components

- `docs/knowledge/*` (All YAML registries)
- `docs/tasks/*`
- Orchestration Context Packs
- Quality Gate verification scripts

---

## 7. Related Policies

- `.agents/policies/documentation-policy.md`
- `.agents/policies/authority-policy.md`
- `.agents/policies/task-state-policy.md`

---

## 8. Open Implementation Questions

1. Implementation of an automated CI/pre-commit YAML validation linter to verify registry schema integrity.
2. Tooling for automated cross-referencing between registry symbols and Python source AST.
