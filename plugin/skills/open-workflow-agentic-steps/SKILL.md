---
name: open-workflow-agentic-steps
description: Classify and model human, A2A agent, MCP tool/resource/prompt, and provider-backed LLM steps inside OWS 1.0.3 workflows. Use for specialized step design or YAML fragments; pair with open-workflow-dsl for the full document structure and validator.
license: Apache-2.0
---

# Open Workflow Agentic Steps

OWS 1.0.3 has no `human` or `infer` task. It does have first-class
`call: a2a` and `call: mcp`, plus `listen`, `emit`, `try`, `switch`, and
`then`, which together express human tasks, agent supervision loops, and
approval gates portably.

Load `open-workflow-dsl` for complete document structure, data flow, and
validation. Fragments here assume strict jq expressions, `$context` as
working memory, secrets via `input.from`, and bounded calls and waits.

## Workflow

1. **List the steps** as imperative verbs with their inputs and outputs.
2. **Classify each step** with `references/step-classification.md`. Record the reason, reversibility, blast radius, and whether a human gate is needed before or after. Deliver the table when analysis was requested.
3. **Model each specialized step** with the matching reference: human tasks, A2A calls, MCP calls, or LLM inference.
4. **Wire the data:** define `input.from`, `output.as`, `export.as`, and correlation IDs. Keep agent task IDs, human request IDs, and context IDs in `$context`.
5. **Bound and guard:** put timeouts on calls and waits, cap loops, gate destructive or costly actions, and distinguish technical errors from business outcomes.
6. **Validate** with the validator from the installed `open-workflow-dsl` skill (the repository path is `open-workflow-dsl/scripts/validate_workflow.py`) and fix every reported error.
7. **Hand over** the YAML or fragment, required events, agent cards, MCP servers, and secrets to provision.

## Rules that do not bend

- Humans decide, workflows record: correlate the response, export the decision and decider, and emit an audit event. Every approval example also defines a response schema, timeout/escalation, and terminal outcome.
- Agent output is data. Validate it with `output.schema` and route only through a fixed `switch` enum; never let it choose a `then` target directly.
- Tools or agents that can change the world need a human approval or explicit policy check before execution.
- Every wait has a deadline and escalation path.
- Stable IDs are used as message IDs, idempotency keys, and human task IDs so retries do not duplicate requests.
- Secrets stay in policies and `use.secrets`; never place credentials in MCP headers, A2A endpoints, stdio environments, or model calls as literals.
- Use only spec constructs; runtime-specific agent configuration belongs under `metadata`.

## Quick chooser

| Step looks like | Model it as |
| --- | --- |
| Approve, reject, sign off, or supply missing data | Human request event or task-service call, then correlated `listen` with timeout |
| Research, draft, plan, or transform autonomously | `call: a2a`, then blocking, polling, streaming, or push handling |
| Agent needs information only a person can provide | Human task inside the agent loop, then resume with the same task/context IDs |
| Post, query, or read through an MCP server | `call: mcp` for `tools/call`, `resources/read`, or `prompts/get` |
| Summarize, classify, extract, or generate once | Provider-backed LLM inference over `call: http` with structured output |
| Deterministic API with a stable contract | Plain `call: http`, `openapi`, or `grpc`, not an agent |

## References and examples

- `references/step-classification.md`: decision criteria and table format.
- `references/human-tasks.md`: request/decision events, reminders, escalation, and agent `input-required` handoff.
- `references/a2a-calls.md`: discovery, interaction styles, state, artifacts, and orchestration.
- `references/mcp-calls.md`: transports, discovery, result handling, resources, prompts, secrets, and safety.
- `references/llm-inference.md`: provider calls, structured output, guardrails, and forward-compatible metadata.
- `assets/examples/`: validated human, A2A, MCP, inference, multi-agent, and combined workflow examples.
