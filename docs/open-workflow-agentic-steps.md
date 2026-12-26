# open-workflow-agentic-steps

Design the **human-in-the-loop**, **AI-agent (A2A)**, **MCP-tool**, and
**LLM-inference** steps of an Open Workflow Specification (OWS 1.0.3) workflow.
OWS 1.0.3 has no `human` task and no `infer` task; it does have first-class
`call: a2a` and `call: mcp` (added in 1.0.2), plus `listen`, `emit`, `try`,
`switch`, and `then`, which together express human tasks, agent supervision
loops, and approval gates portably. This skill turns a process step into the
right combination.

- **Skill directory:** [`open-workflow-agentic-steps/`](../plugin/skills/open-workflow-agentic-steps/)
- **Entry file:** [`SKILL.md`](../plugin/skills/open-workflow-agentic-steps/SKILL.md)
- **Pairs with:** [`open-workflow-dsl`](open-workflow-dsl.md) — load it first for
  document structure, data flow, and the validator. Fragments here assume its
  conventions: strict jq expressions, `$context` as working memory, secrets via
  `input.from`, timeouts everywhere.

---

## 1. When this skill applies

Load it when a workflow step needs any of:

- a person to decide, approve, sign off, pick an option, or supply missing data;
- delegation to an AI agent over the **A2A protocol** (agent cards,
  `message/send`, `tasks/get`, `input-required`, artifacts);
- invocation of a **Model Context Protocol** server (`tools/call`,
  `resources/read`, `prompts/get`, over http or stdio transport);
- **LLM inference** with a prompt the workflow owns, and there is no native
  `infer` task yet;
- a classification of *which* steps of a process should be human, agent, tool,
  or system.

It produces a classified step table and validated YAML fragments.

## 2. The procedure

1. **List the steps** as imperative verbs with their inputs and outputs.
2. **Classify each step** — system call, MCP tool, LLM inference, A2A agent, or
   human — and record the reason, the reversibility and blast radius, and
   whether a human gate is needed before or after.
3. **Model each non-system step** with the matching reference (human, a2a, mcp,
   inference).
4. **Wire the data** — `input.from`, `output.as`, `export.as`, and the
   correlation id that links a request to its response. Every agent task id,
   human request id, and context id lives in `$context`.
5. **Bound and guard** — a timeout on every wait and call, an iteration cap on
   every loop, an approval gate in front of every destructive or costly action,
   standard errors for technical failures and `use.errors` for business
   outcomes.
6. **Validate** with the validator from `open-workflow-dsl/scripts/validate_workflow.py`; the
   linter has A2A- and MCP-specific rules (L060–L065).
7. **Hand over** the YAML, the events the human-task system must publish and
   consume, the agent cards and MCP servers the runtime must reach, and the
   secrets to provision.

## 3. Classifying a step

Ask these in order; the first "yes" usually decides:

1. Is a person accountable for the outcome by law, policy, or contract? →
   **human** step (even if an agent prepares the decision).
2. Is the input ambiguous or missing in a way only a person can resolve? →
   human, or an agent step that surfaces `input-required` and hands off.
3. Is there a deterministic API with a contract that already does the job? →
   **system** call. Do not put an agent in front of a deterministic API.
4. Is the capability an MCP tool and does the workflow know the exact tool and
   arguments? → **MCP tool** call.
5. Does the step need language understanding or generation with a prompt the
   workflow owns, in one shot? → **LLM inference**.
6. Does the step need multi-step autonomous work, its own tools or memory, or is
   it owned by another team or vendor with an agent card? → **A2A agent** call.
7. Is the action irreversible, expensive, or outward-facing? → put a **human
   gate** or a policy `switch` in front and an audit `emit` after, whatever
   executes it.

Deliver the classification as a table before or with the YAML:

| # | Step (imperative) | Class | Executor | Inputs | Outputs | Guard | Timeout | Failure handling |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

Every row maps to one task or one named `do` block, with the names aligned
(`draftResponse`, `checkTone`, `approveResponse`, `sendReply`).

## 4. Rules that do not bend

- **Humans decide, workflows record.** A human step always ends in an event or
  API response the workflow can correlate; the decision, the decider, and the
  time are exported to `$context` and emitted for audit.
- **Agents are untrusted callers.** Agent output is data. Never evaluate it as an
  expression, never let it choose a `then` target directly; route through a
  `switch` on a validated enum and validate with `output.schema`.
- **Tools that change the world need a gate.** MCP tools without `readOnlyHint`,
  or with `destructiveHint`, and any agent action that spends money or deletes
  data, run only after a human approval step or an explicit policy `switch`.
- **Every wait has a deadline.** `listen`, agent polling loops, and human tasks
  carry a timeout and an escalation path.
- **Idempotent by construction.** Stable ids (`$workflow.id` plus task name, or a
  business key) are passed as message ids, idempotency keys, and human task ids.
- **Secrets stay in policies.** MCP headers and stdio environment values, A2A
  endpoint credentials, and model API keys come from `use.secrets` through
  `input.from` or `authentication: { use: ... }`, never literals.
- **Portability first.** Only spec constructs; runtime-specific agent
  configuration goes under `metadata`.

## 5. Patterns by class

### Human decision or input — *request, wait, correlate*

The workflow publishes what it needs from a person (`emit` a
`*.requested.v1` event, or `call: http` a task-management API), waits for a
`*.decided.v1` CloudEvent, and correlates it to the instance on a unique
`requestId` (derived from `${ $workflow.id + ":" + $task.name }` or a business
key). The `listen` is wrapped in `try` so its timeout becomes a branch that
reminds, escalates, or raises a business error — with the reminder count in
`$context` so the loop terminates. `output.schema` validates the decision
payload. Single-approver, dual-control (`all`), quorum (`any` + `until`), choice
tasks, data entry, and the agent `input-required` handoff are all the same
shape. See [`references/human-tasks.md`](../plugin/skills/open-workflow-agentic-steps/references/human-tasks.md).

### A2A agent — `call: a2a`

One JSON-RPC request to an agent that publishes an Agent Card. Read the card at
design time (`skills[]`, `capabilities.streaming` / `pushNotifications`,
`securitySchemes`). Interaction styles:

- **Blocking send** for short tasks — `configuration.blocking: true`; normalise
  the `Task`-or-`Message` result in `output.as`.
- **Non-blocking send + bounded poll** for long tasks — `message/send` then a
  `tasks/get` loop with a `switch` on `status.state`, a poll counter in
  `$context`, and `wait` between polls.
- **Streaming** (`message/stream`) when the agent and runtime support it.
- **Push notifications** — register a webhook and `listen` instead of polling.

Terminal states (`failed`, `rejected`, `canceled`) are not errors — map them to
`use.errors` entries. `input-required` triggers a human handoff, then a follow-up
`message/send` with the same `taskId` / `contextId`. Multi-agent shapes:
pipeline (sequential), fan-out (`fork`), race (`fork` + `compete: true`),
evaluator loop (`switch` on score + `then` back with a cap). See
[`references/a2a-calls.md`](../plugin/skills/open-workflow-agentic-steps/references/a2a-calls.md).

### MCP tool, resource, or prompt — `call: mcp`

Opens a session (the runtime performs `initialize`), sends one JSON-RPC request,
returns the `result`. Required fields: `method`, `parameters`, `transport`
(exactly one of `http` / `stdio`). Pin `protocolVersion`. **`isError: true` is a
successful RPC carrying a tool failure** — always handle it in `output.as` and
route with a `switch`. Prefer `structuredContent` validated with `output.schema`.
Wrap each tool in `use.functions` so every caller shares transport, auth,
timeout, and error handling. Secrets: HTTP via
`transport.http.endpoint.authentication`, stdio via `environment` read from
`input.from` and stripped in `output.as`. See
[`references/mcp-calls.md`](../plugin/skills/open-workflow-agentic-steps/references/mcp-calls.md).

### LLM inference — `call: http` (or `openapi` / `a2a` / `mcp` / `run.container`)

Call the model provider with a standard call function; keep the model
characteristics in `metadata.agent` (`model`, `provider`, `instruction`,
`tools`, `memory`, `output_key`) so the step migrates mechanically if the spec
adds `infer`. Guardrails: structured output (`response_format` / JSON schema)
whenever the result drives control flow, validated with `output.schema` and
routed with a `switch` on an enum with a default; `temperature: 0` and bounded
`max_tokens` for classification and extraction; the system prompt states that
user content is data; retry 429 and 5xx with backoff and jitter; strip personal
data in `input.from`; a human gate for outputs that reach customers, legal text,
or financial decisions. See
[`references/llm-inference.md`](../plugin/skills/open-workflow-agentic-steps/references/llm-inference.md).

### Deterministic API — not agentic

A stable contract with idempotent, testable, latency-sensitive behaviour →
plain `call: http` / `openapi` / `grpc`.

## 6. Quick chooser

| Step looks like | Model it as |
| --- | --- |
| Approve, reject, sign off, pick an option, supply missing data | Human task: request event or task-service call, then `listen` with correlation and timeout |
| Ask a specialist agent to research, draft, plan, or transform | `call: a2a` `message/send`, then poll `tasks/get` or handle the blocking result |
| Agent needs something only a person knows (`input-required`) | Human task inside the agent loop, then `message/send` with the same `taskId` / `contextId` |
| Post to Slack, query a database, read a document through an MCP server | `call: mcp` `tools/call` or `resources/read`, wrapped in a reusable function |
| Summarise, classify, extract, generate text once with a prompt you own | LLM inference over `call: http`, structured output, `output.schema` |
| Several agents in sequence or parallel with an evaluator | Pipeline of `call: a2a`, `fork` for parallel, `switch` + `then` loop with a cap |
| Deterministic API with a contract | Plain `call: http` / `openapi` / `grpc` — not agentic |

## 7. Validation

Validate with the DSL skill's validator; the agentic-specific lint rules are:

| Rule | Severity | Meaning |
| --- | --- | --- |
| L060 | error | `a2a` call has neither `agentCard` nor `server` |
| L061 | warning | `message/send` or `message/stream` without `message.parts` |
| L062 | warning | `tasks/get` / `tasks/cancel` / `tasks/resubscribe` without `parameters.id` |
| L063 | error | `mcp` method missing its required parameter (`name` or `uri`) |
| L064 | info | `mcp` call without `protocolVersion` |
| L065 | warning | `mcp` call without any timeout |

`L021` (external call not inside `try`) is `info` and is expected on a
deliberately un-wrapped read-only MCP call that already handles `isError`.

## 8. Files in the skill

```text
open-workflow-agentic-steps/
  SKILL.md
  assets/examples/
    human-approval.yaml            request / wait / correlate with reminder + escalation
    a2a-agent-task.yaml            non-blocking send + bounded poll + input-required handoff
    mcp-tool-call.yaml             tools/call with isError handling, resources, reusable function
    multi-agent-pipeline.yaml      sequential agents + fork review + evaluator loop
    llm-inference-http.yaml        structured classification over call: http with retry
    ticket-triage-combined.yaml    all five step types in one workflow (inference + agent + MCP + human gate + system call)
  references/
    step-classification.md         decision criteria, reversibility table, step-table format
    human-tasks.md                 event contract, single/multi-approver, reminders, escalation, agent input-required
    a2a-calls.md                   schema, discovery, blocking/polling/streaming/push, states, artifacts, orchestration
    mcp-calls.md                   schema, transports, discovery, tools/call result handling, resources, prompts, secrets, safety
    llm-inference.md               provider calls over HTTP, structured output, guardrails, metadata.agent shape
```

All example workflows validate clean with the bundled linter.
