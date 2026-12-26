# Classifying steps: system, tool, inference, agent, or human

## Criteria

Ask these in order for each step. The first "yes" usually decides.

1. **Is a person accountable for the outcome by law, policy, or contract?** (approvals above a threshold, hiring, medical, legal, financial release, customer commitments) Then it is a **human** step, even if an agent prepares the decision.
2. **Is the input ambiguous or missing in a way only a person can resolve?** Human step, or an agent step that will surface `input-required` and hand off to a human.
3. **Is there a deterministic API with a contract that already does the job?** **System** call (`http`, `openapi`, `grpc`, `asyncapi`). Do not put an agent in front of a deterministic API.
4. **Is the capability exposed by an MCP server and does the workflow know exactly which tool and arguments to use?** **MCP tool** call. The workflow supplies the reasoning; the tool supplies the effect.
5. **Does the step need language understanding or generation with a prompt the workflow owns, in one shot?** **LLM inference** (HTTP to the provider today, `infer` when the spec adds it).
6. **Does the step need multi-step autonomous work, its own tools or memory, or is it owned by another team or vendor that publishes an agent card?** **A2A agent** call.
7. **Is the action irreversible, expensive, or outward-facing?** Whatever executes it, put a **human gate** or a policy `switch` in front, and an audit `emit` after.

## Signals per class

| Class | Strong signals | Weak fit when |
| --- | --- | --- |
| System | Stable contract, idempotent, testable, latency-sensitive | Requires judgement or free-text interpretation |
| MCP tool | Server exposes the action with a JSON schema; arguments known at design time; needs typed result | Tool choice itself requires reasoning (then an agent decides and calls the tool) |
| LLM inference | Single prompt, bounded output, structured schema, cheap to retry | Needs tool use, long horizon, external memory |
| A2A agent | Multi-step, tool-using, stateful, vendor- or team-owned, returns artifacts | Task is deterministic or must finish in milliseconds |
| Human | Accountability, ambiguity, ethics, exceptions, low volume, high stakes | High volume with clear rules (automate, keep sampling review) |

## Reversibility and blast radius

Rate each step:

| Reversibility | Examples | Guard |
| --- | --- | --- |
| Reversible, internal | draft text, compute score, read data | none beyond validation |
| Reversible, external | send internal notification, create ticket | idempotency key |
| Hard to reverse | send customer email, post publicly, change config | human gate or strict policy switch, audit event |
| Irreversible or costly | payments, deletions, legal filings, purchases | human gate always, dual control when policy requires |

Agents and MCP tools inherit the guard of the most severe action they can take. If an agent card lists a skill that can delete or pay, the workflow gates the agent's outcome before applying it, or calls the agent in a read-only or proposal mode.

## Step table format

Deliver the classification as a table before or with the YAML:

| # | Step (imperative) | Class | Executor | Inputs | Outputs | Guard | Timeout | Failure handling |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Validate request | System | JSON schema on input | request | request | none | n/a | fault (validation) |
| 2 | Draft response | Agent (A2A) | support-drafter agent card | ticket, history | draft, citations | none | 5 min poll cap | retry once, then human |
| 3 | Check tone | MCP tool | style-server `lint_tone` | draft | findings | read-only | 30 s | continue without |
| 4 | Approve response | Human | support lead via task UI | draft, findings | decision, editedDraft | is the gate | 4 h, remind at 2 h | escalate to manager |
| 5 | Send reply | System | helpdesk API | editedDraft | messageId | after step 4 | 20 s | retry transient |

Every row maps to one task or one named `do` block in the YAML. Keep the names aligned (`draftResponse`, `checkTone`, `approveResponse`, `sendReply`).

## Common mis-classifications

- Using an agent to call an API the workflow could call directly. Move the API call to a system task and give the agent only what needs judgement.
- Modelling a human as an HTTP call that blocks. Humans take hours; use `listen` with correlation and a timeout, not a synchronous request.
- Treating an MCP `tools/call` result with `isError: true` as success because the call returned. Check `isError` and raise.
- Letting an agent's reply select the next task. Map replies to a fixed enum with a `switch` and a default branch.
- Leaving an evaluator loop unbounded. Cap iterations in `$context` and exit to a human step.
