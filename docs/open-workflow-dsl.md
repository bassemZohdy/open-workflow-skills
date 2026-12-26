# open-workflow-dsl

Create, update, review, and validate workflow definitions written in the **Open
Workflow Specification** DSL (OWS, formerly Serverless Workflow; DSL version
`1.0.3`; YAML or JSON). The deliverable is one workflow file that a conforming
OWS runtime can execute unchanged.

- **Skill directory:** [`open-workflow-dsl/`](../plugin/skills/open-workflow-dsl/)
- **Entry file:** [`SKILL.md`](../plugin/skills/open-workflow-dsl/SKILL.md)
- **Authoritative upstream:** `dsl.md` and `dsl-reference.md` in
  <https://github.com/open-workflow-specification/specification>. The bundled
  references condense the spec; where they disagree, the spec wins.

---

## 1. When this skill applies

Load it when the request is to write, generate, edit, refactor, migrate, lint,
or review a `workflow.yaml` for Open Workflow / Serverless Workflow or one of its
runtimes (Synapse, SonataFlow, Lemline, Quarkus Flow, Zigflow, EventMesh
Workflow), or when the request mentions OWS tasks (`call`, `do`, `emit`, `for`,
`fork`, `listen`, `raise`, `run`, `set`, `switch`, `try`, `wait`, `schedule`),
`catalogs`, `extensions`, or runtime expressions with jq.

It also covers decomposing a business process into tasks, data flow with
`$context`, fault tolerance, events, scheduling, secrets, and schema validation
with the bundled linter.

For steps that need a person, an AI agent (A2A), an MCP tool, or a single LLM
call, pair it with [`open-workflow-agentic-steps`](open-workflow-agentic-steps.md).

## 2. What it produces

1. One workflow file (`<namespace>-<name>.yaml` by convention), valid against the
   bundled OWS 1.0.3 JSON schema and clean under the linter.
2. A short handover: the task sequence in plain language, the events and secrets
   the runtime must provide, and any assumptions or placeholders.

## 3. The procedure

| Step | What happens |
| --- | --- |
| 1. Understand the process | Collect the trigger (request, schedule, or event), inputs, outputs, actors, systems, decision points, failure modes, and non-functional needs (SLAs, retries, audit). |
| 2. Decompose into tasks | Write the step list as imperative verbs. Classify every step: deterministic system call, MCP tool, AI agent, LLM inference, or human decision. Merge steps that are one unit of work; split steps that mix concerns. |
| 3. Model the data flow | Decide the workflow input schema, what each task consumes (`input.from`), what it produces (`output.as`), and what must survive across tasks (`export.as` into `$context`). |
| 4. Design fault tolerance | For each external interaction decide timeout, retry policy, which errors to catch, and compensation. |
| 5. Write the YAML | Start from `assets/templates/workflow-skeleton.yaml`. Fill `document`, `input.schema`, `use`, `do`, `output`. |
| 6. Validate | Run the bundled validator; fix every error, then judge each warning. |
| 7. Deliver | Hand over the file plus the narrative. |

### Modes

- **Create** — new workflow from a description, a diagram, OpenAPI/AsyncAPI
  documents, or an existing process definition (BPMN, Step Functions, Argo).
  Foreign concepts are mapped to OWS tasks; vendor-specific fields are dropped.
- **Update** — change an existing workflow. Task names other systems reference
  are preserved, `document.version` is bumped by semver, the data contract is
  kept unless the change requires otherwise, and validation is re-run.
- **Review** — report findings against the spec and the best-practice checklist
  without rewriting, unless asked to fix.

## 4. Document structure

```yaml
document:            # required
  dsl: '1.0.3'       # required, quoted
  namespace: sales   # required, kebab-case, matches ^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$
  name: order-fulfilment  # required, same pattern
  version: '1.2.0'   # required, quoted semver
  title: Order fulfilment
  summary: |         # Markdown: purpose, trigger, inputs, outputs, required secrets, emitted/consumed events
    ...
  tags: { team: commerce }
  metadata: {}
input:
  schema: { format: json, document: { type: object, ... } }
  from: ${ .order }
use:                 # reusable components, referenced by name
  authentications: { ... }
  catalogs: { ... }
  errors: { ... }
  extensions: [ ... ]
  functions: { ... }
  retries: { ... }
  secrets: [ ... ]
  timeouts: { ... }
do: [ ... ]          # required: ordered list of single-key maps { taskName: task }
timeout: { after: { minutes: 30 } }   # or a name from use.timeouts
output: { schema: {...}, as: '${ ... }' }
schedule: { every | cron | after | on: ..., read: data | envelope | raw }
evaluate: { language: jq, mode: strict | loose }
```

## 5. Task types

`call` selects a function and passes `with:`. Built-ins every runtime supports:
`http`, `openapi`, `grpc`, `asyncapi`, `a2a`, `mcp`. Anything else is a custom
function (a name from `use.functions`, `name:version@catalog`, or a URI).

| Need | Task |
| --- | --- |
| Call an API or service | `call: http` / `openapi` / `grpc` / `asyncapi` |
| Talk to an AI agent | `call: a2a` — see the agentic-steps doc |
| Use an MCP tool, prompt, or resource | `call: mcp` — see the agentic-steps doc |
| Reuse a named or cataloged function | `call: <name>` or `call: name:version@catalog` |
| Group steps sequentially | `do` |
| Run steps concurrently, optionally race | `fork` (`compete: true` = first wins) |
| Loop over a collection | `for` (+ optional `while`) |
| Branch on data | `switch` with `when` / `then` |
| Wait for external events, humans, callbacks | `listen` with `one` / `any` / `all`, correlation, `until` |
| Publish a fact | `emit` |
| Transform or seed data | `set` |
| Attempt with retries and fallbacks | `try` / `catch` |
| Signal a business failure | `raise` |
| Pause | `wait` |
| Run code, containers, shell, or a subflow | `run` |

Every task also accepts: `if`, `input.schema` / `input.from`, `output.schema` /
`output.as`, `export.schema` / `export.as`, `timeout`, `then`, `metadata`.

Full property tables with minimal examples are in
[`references/task-reference.md`](../plugin/skills/open-workflow-dsl/references/task-reference.md).

## 6. Conventions

- **Task names** — imperative camelCase (`getOrder`, `awaitApproval`), unique in
  their scope. Names are API: `then` directives, lifecycle events, and error
  `instance` pointers use them.
- **Quoting** — always quote `version`, `dsl`, and any value YAML would coerce
  (`'1.0'`, `'0123'`, `'yes'`). Quote every `${ }` inside a flow mapping or flow
  sequence, and any expression containing `:` or `#`. `on:` is a schedule key —
  leave it unquoted only if the parser follows YAML 1.2 semantics.
- **Expressions** — jq in `strict` mode; every expression is `${ ... }`. Inside,
  `.` is the transformed task input. Descriptors: `$context`, `$input`,
  `$output`, `$task`, `$workflow`, `$runtime`, `$authorization`, and `$secrets`
  (only inside `input.from`).
- **Flow directives do not cross scopes** — `then` can only target a task in the
  same list. A task inside `try`/`do` continues by declaration order, or you put
  `then:` on the enclosing block (a `catch`'s `then` runs in the outer scope).
- **Reuse** — shared authentication, retries, timeouts, errors, and functions go
  under `use` and are referenced by name; one-off definitions are inlined.
- **Secrets** — never inlined. Declared in `use.secrets`, read via `$secrets` in
  `input.from`, or supplied through `authentication: { use: <policy> }` with
  secret-backed policies.
- **Portability** — standard error types, standard call functions, ISO 8601 or
  object durations, CloudEvents attributes, `run.workflow` for composition.
  Runtime-specific data goes in `metadata`, never in unknown properties (the
  schema rejects them).

## 7. Data flow

Every workflow and task passes data through the same pipeline:

1. Workflow `input.schema` validates the raw input, then `input.from` transforms
   it. The result is the raw input of the first task and the initial `$context`.
2. Task `if` runs on the raw task input; a skipped task passes its raw input
   through unchanged.
3. Task `input.schema` validates, then `input.from` transforms — the result is
   `$input` and the `.` root for every expression in the task.
4. The task executes and produces a raw output.
5. `output.as` transforms it; `output.schema` validates it — this is `$output`
   and the next task's raw input.
6. `export.as` (evaluated on the transformed output) **replaces** `$context`;
   `export.schema` validates it.
7. The last task's transformed output goes through workflow `output.as` /
   `output.schema`.

Defaults are identity everywhere. `$secrets` is the exception to "available
everywhere" — the spec restricts it to `input.from`; read a secret there and
reference the resulting field in the task body, then strip it in `output.as`.

Keep `$context` small and named (`export.as: ${ $context + { order: . } }`).
Details, argument-availability table, and jq idioms are in
[`references/data-flow-and-expressions.md`](../plugin/skills/open-workflow-dsl/references/data-flow-and-expressions.md).

## 8. Fault tolerance

Errors are RFC 7807 problem details. Standard types (under
`https://open-workflow-specification.org/spec/1.0.0/errors/`): `configuration`
(400), `validation` (400), `expression` (400), `authentication` (401),
`authorization` (403), `timeout` (408), `communication` (500), `runtime` (500).
Business errors are declared once in `use.errors` with a domain URI.

For every `call`, `run`, `listen`, and long `wait`, decide explicitly: timeout,
retry (only for transient failures and only when idempotent or de-duplicated),
catch-and-continue, catch-and-compensate, or fault (let it propagate). Retries
use exponential backoff with jitter and both an attempt and a duration limit.
Side-effecting calls carry a stable idempotency key
(`${ $workflow.id + ":" + $task.name }`).

Patterns (retry-then-fallback, saga compensation, human wait with escalation,
circuit breaking) are in
[`references/fault-tolerance.md`](../plugin/skills/open-workflow-dsl/references/fault-tolerance.md).

## 9. Events and scheduling

Events are CloudEvents; types are reverse-DNS and versioned
(`com.example.orders.placed.v1`). `emit` publishes a fact after the side effect
it describes has succeeded. `listen` waits mid-flow with `one` / `any` / `all`
strategies, a `correlate` key that links the event to the instance, and a
timeout. `schedule.on` creates a new instance per matching event; a leading
`listen` waits inside a running instance. Exactly one of `every` / `cron` /
`after` / `on` per workflow. See
[`references/events-and-scheduling.md`](../plugin/skills/open-workflow-dsl/references/events-and-scheduling.md).

## 10. Validation

```bash
pip install pyyaml jsonschema        # jsonschema >= 4.18
python open-workflow-dsl/scripts/validate_workflow.py path/to/workflow.yaml
```

Options: `--format json`, `--strict` (warnings fail the exit code), `--no-lint`
(schema only), `--schema-url <url>` (validate against a hosted schema). Exit code
0 = no errors.

Two passes: **schema validation** (Draft 2020-12 against the bundled OWS 1.0.3
schema, copied unmodified from the spec repo), then **lint rules** for things the
schema cannot express.

| Rule | Severity | Meaning |
| --- | --- | --- |
| L001 | warning | `dsl` differs from the schema version |
| L002 | error | `version` / `dsl` not a quoted string |
| L003 / L004 | info | No `title`/`summary`; no workflow `input.schema` |
| L010 | warning | Task name is not camelCase |
| L011 | error | Duplicate task name in a scope |
| L012 | error | `then` targets a task outside the scope or that does not exist |
| L013 / L014 | error / info | More than one `switch` default; no default |
| L020 | warning | External call or container without a timeout |
| L021 | info | External call not inside `try` |
| L030 | warning | Literal credential or credential-like value |
| L031 | error | `$secrets` outside `input.from` |
| L032 / L033 | warning | Secret not declared; unbalanced `${` |
| L050 | warning | `listen` without a timeout |
| L060–L065 | error / warning / info | A2A- and MCP-specific shape checks |
| L070 | warning | Unreachable task |
| L100 | warning | Plain `http://` endpoint |
| L110 | info | Custom error type where a standard one may fit |

The review rubric (validity, intent, data contract, resilience, events,
portability, security, readability) and the update procedure are in
[`references/validation-and-review.md`](../plugin/skills/open-workflow-dsl/references/validation-and-review.md).

## 11. Files in the skill

```text
open-workflow-dsl/
  SKILL.md
  scripts/
    validate_workflow.py               schema + lint validator
  assets/
    workflow.schema.yaml               OWS 1.0.3 JSON schema (verbatim from the spec repo)
    templates/workflow-skeleton.yaml   starting point
    examples/order-fulfilment.yaml     complete workflow exercising most task types; validates clean
  references/
    task-reference.md                  every task and component, required fields, minimal examples
    data-flow-and-expressions.md       the pipeline, expression arguments, jq idioms
    fault-tolerance.md                 errors, retries, timeouts, compensation
    events-and-scheduling.md           emit, listen strategies, correlation, schedules
    best-practices.md                  the full authoring checklist
    validation-and-review.md           validator usage, lint rules, update and review procedure
  tests/
    test_validate_workflow.py          validator regression tests
```
