---
name: open-workflow-dsl
description: Create, update, review, and validate Open Workflow Specification (OWS) 1.0.3 workflow YAML/JSON. Use for task composition, jq data flow, control flow, retries/errors, events, scheduling, secrets, and schema validation; pair with open-workflow-agentic-steps for human, A2A, MCP, or LLM steps.
license: Apache-2.0
---

# Open Workflow DSL

Author workflow definitions that a conforming Open Workflow Specification
(OWS) runtime can execute unchanged. The output is one YAML file per workflow,
valid against the OWS 1.0.3 schema and following the DSL's own design
principles: imperative verbs, implicit defaults, inline where reuse is
unnecessary, reusable components where they are, and clear language.

The authoritative sources are `dsl.md` and `dsl-reference.md` in
<https://github.com/open-workflow-specification/specification>. The references
in this skill condense them; when they disagree, the specification wins and
the reference should be corrected.

Version status (checked 2026-11-06): `1.0.3` is the current published DSL and
the version the bundled schema validates. The specification's `main` branch
already uses `1.0.4`, which is unreleased; keep `dsl: '1.0.3'` until a 1.0.4
schema is published and the bundled schema (the published 1.0.3 release file, not a `main` snapshot) is refreshed. The upstream watch
(`scripts/upstream_sources.json` in the source repository) tracks this.

## Workflow

1. **Understand the process.** Collect the trigger, inputs, outputs, actors, systems, decisions, failure modes, and non-functional needs. Ask only when the answer changes the structure.
2. **Decompose into tasks.** Write imperative step names and classify each step as a deterministic system call, MCP tool, A2A agent, LLM inference, or human decision. For the last four, load `open-workflow-agentic-steps`. Read `references/task-reference.md`.
3. **Model the data flow.** Decide the workflow input/output schemas, each task's `input.from` and `output.as`, and what must survive in `$context`. Read `references/data-flow-and-expressions.md`.
4. **Design fault tolerance.** For each external interaction decide timeout, retry policy, errors to catch, and compensation. Read `references/fault-tolerance.md`.
5. **Write the YAML.** Start from `assets/templates/workflow-skeleton.yaml`. Fill `document`, `input.schema`, `use`, `do`, and `output`.
6. **Validate.** Run the bundled validator and fix every error, then judge warnings:
   ```bash
   cd /path/to/open-workflow-dsl && python3 scripts/validate_workflow.py path/to/workflow.yaml
   ```
   Read `references/validation-and-review.md` when reviewing or updating an existing workflow.
7. **Deliver.** Hand over the file plus a short narrative of the task sequence, events and secrets the runtime must provide, and assumptions or placeholders.

## Modes

- **Create:** build a new workflow from a description, diagram, API specification, or foreign process definition.
- **Update:** preserve externally referenced task names, bump `document.version` by semver, preserve the data contract unless the change requires otherwise, and re-run validation.
- **Review:** report findings against the specification and best-practice checklist without rewriting unless asked to fix.

## Conventions

- **Document:** `dsl: '1.0.3'`, valid kebab-case `namespace` and `name`, quoted semver `version`, plus a title and summary that state purpose, trigger, inputs, outputs, required secrets, and emitted events.
- **Task names:** imperative camelCase (`getOrder`, `awaitApproval`, `notifyCustomer`), unique within their scope. Names are API identifiers for `then`, lifecycle events, and error pointers.
- **Expressions:** default language is jq in strict mode; use `${ ... }` and the variables defined by the spec. Quote expressions containing YAML-significant characters.
- **Reuse:** put shared authentication, retries, timeouts, errors, and functions under `use`; inline one-off definitions.
- **Secrets:** never inline credentials. Declare them in `use.secrets` and read them only through `input.from`, or use a secret-backed authentication policy.
- **Flow:** rely on declaration order; use `then` only for jumps within the same scope, `exit` to leave a scope, and `end` to finish the workflow.
- **Portability:** prefer standard error types, standard call functions, ISO 8601/object durations, CloudEvents attributes, and `run.workflow` for composition. Put runtime-specific metadata under `metadata`.
- **Documentation:** add workflow-level `input.schema` and `output.schema`, task schemas where contracts matter, and `metadata.description` on non-obvious tasks.

## Quick task chooser

| Need | Task |
| --- | --- |
| Call an API or service | `call: http`, `openapi`, `grpc`, or `asyncapi` |
| Talk to an AI agent | `call: a2a` (agentic skill) |
| Use an MCP tool, prompt, or resource | `call: mcp` (agentic skill) |
| Reuse a named or cataloged function | `call: <name>` or `call: name:version@catalog` |
| Group steps sequentially | `do` |
| Run steps concurrently | `fork` |
| Loop or branch | `for` or `switch` |
| Wait for events or humans | `listen` |
| Publish, transform, retry, fail, pause, or run code | `emit`, `set`, `try`, `raise`, `wait`, or `run` |

## References

- `scripts/`: bundled schema-and-lint validator.
- `references/task-reference.md`: every task and component with required fields and minimal examples.
- `references/data-flow-and-expressions.md`: the data pipeline and jq idioms.
- `references/fault-tolerance.md`: errors, retries, timeouts, and compensation.
- `references/events-and-scheduling.md`: emit, listen, correlation, and schedules.
- `references/best-practices.md`: the full review checklist.
- `references/validation-and-review.md`: validator usage, lint rules, and update procedure.
- `assets/examples/order-fulfilment.yaml`: a complete workflow exercising most task types.
