# A2A agent calls

`call: a2a` sends one JSON-RPC request to an agent that publishes an Agent Card ([A2A protocol](https://a2a-protocol.org/)). The output is the JSON-RPC `result`; RPC failures raise `https://open-workflow-specification.org/spec/1.0.0/errors/runtime` (status 500). For `message/stream` and `tasks/resubscribe` the output is an array of every streamed result in order.

## Schema (OWS 1.0.3)

```yaml
- askAgent:
    call: a2a
    with:
      method: message/send            # required, one of the list below
      agentCard:                      # externalResource; preferred (carries securitySchemes)
        endpoint:
          uri: https://agent.example.com/.well-known/agent-card.json
          authentication: { use: agentAuth }
      # server: { uri: https://agent.example.com/a2a, authentication: { use: agentAuth } }   # used only when agentCard is absent
      parameters:                     # object or expression string; runtime expressions allowed inside
        message:
          parts:
            - kind: text
              text: ${ .prompt }
```

Methods: `message/send`, `message/stream`, `tasks/get`, `tasks/list`, `tasks/cancel`, `tasks/resubscribe`, `tasks/pushNotificationConfig/set|get|list|delete`, `agent/getAuthenticatedExtendedCard`.

For `message/send` and `message/stream`, runtimes default `message.messageId` to a UUID and `message.role` to `user`. Set `messageId` yourself when the send must be idempotent across retries (`'${ $workflow.id + ":" + $task.name }'`).

The linter requires `agentCard` or `server`, `message.parts` on sends, and `parameters.id` on `tasks/get`, `tasks/cancel`, `tasks/resubscribe`.

## Protocol versions (checked 2026-11-06)

OWS `call: a2a` speaks the **A2A 0.3 JSON-RPC surface**. Its `method` enum
(unchanged on the OWS 1.0.4 development branch) uses the 0.3 slash names and
has no protocol-version field. A2A 1.0 (released 2026-03-12) renamed the
operations (`SendMessage`, `SendStreamingMessage`, `GetTask`, `ListTasks`,
`CancelTask`, `SubscribeToTask`, `*TaskPushNotificationConfig`,
`GetExtendedAgentCard`), dropped the `kind` discriminator on parts and stream
events, and uses enum-style values such as `ROLE_USER` and
`TASK_STATE_INPUT_REQUIRED`.

- Keep the 0.3 shapes in OWS documents: `kind: text` parts, lowercase
  `user` roles, and state values such as `input-required` in `switch` cases.
- Target a 0.3-compatible interface. A 1.0 agent can advertise 0.3 and 1.0
  side by side in its card's `supportedInterfaces[]` (each with its own
  `protocolVersion`); point `server` at the 0.3 interface URL when the card's
  default is 1.0-only.
- If the agent serves only A2A 1.0, `call: a2a` cannot reach it portably.
  Either wait for runtime support, or use a documented `call: http` JSON-RPC
  fallback that sends the `A2A-Version: 1.0` header and the 1.0 method/field
  names, and record it as runtime-specific in the handover.

## Discovery and authentication

- The card lives at `/.well-known/agent-card.json` (A2A 0.3+). Read it at design time: `skills[]` says what the agent does, `capabilities.streaming` and `capabilities.pushNotifications` decide the interaction style, `securitySchemes`/`security` say how to authenticate, `defaultInputModes`/`defaultOutputModes` say what parts it accepts.
- Attach credentials with an `authentication` policy on the `agentCard.endpoint` (or on `server`). How a runtime maps the card's `securitySchemes` to that policy is runtime-specific; state the assumption in the handover and test against the target runtime (Synapse is the reference implementation).
- Use `agent/getAuthenticatedExtendedCard` only when the public card advertises `supportsAuthenticatedExtendedCard` (0.3) or `capabilities.extendedAgentCard` (1.0) and the extra skills matter.

## Interaction styles

### Blocking send (short tasks)

```yaml
parameters:
  message: { parts: [ { kind: text, text: '${ .prompt }' } ] }
  configuration:
    blocking: true
    acceptedOutputModes: [ text/plain, application/json ]
    historyLength: 0
```
The result is a `Task` (has `status.state`) or a `Message` (has `parts`) depending on the agent. Normalise:

```yaml
output:
  as: >-
    ${ if .kind == "task"
       then { state: .status.state, taskId: .id, contextId: .contextId,
              text: ([ .artifacts[]?.parts[]? | select(.kind == "text") | .text ] | join("\n")),
              data: ([ .artifacts[]?.parts[]? | select(.kind == "data") | .data ]) }
       else { state: "completed", taskId: null, contextId: .contextId,
              text: ([ .parts[] | select(.kind == "text") | .text ] | join("\n")), data: [] }
       end }
```

### Non-blocking send with polling (long tasks)

```yaml
- startAgentTask:
    call: a2a
    with:
      method: message/send
      agentCard: { endpoint: https://agent.example.com/.well-known/agent-card.json }
      parameters:
        message:
          messageId: '${ $workflow.id + ":startAgentTask" }'
          parts: [ { kind: text, text: '${ .brief }' } ]
        configuration: { blocking: false }
    timeout: { after: { seconds: 30 } }
    export:
      as: >-
        '${ $context + { agentTask: (if .kind == "message" then { resultKind: "message", id: null, contextId: .contextId, state: "completed", artifacts: [{ parts: .parts }] } else { resultKind: "task", id: .id, contextId: .contextId, state: .status.state, artifacts: (.artifacts // []) } end), polls: 0 } }'

- pollAgentTask:
    call: a2a
    with:
      method: tasks/get
      agentCard: { endpoint: https://agent.example.com/.well-known/agent-card.json }
      parameters:
        id: ${ $context.agentTask.id }
        historyLength: 0
    timeout: { after: { seconds: 15 } }
    export:
      as: '${ $context + { agentTask: ., polls: ($context.polls + 1) } }'

- routeOnState:
    switch:
      - completed:
          when: ${ .status.state == "completed" }
          then: collectArtifacts
      - needsInput:
          when: ${ .status.state == "input-required" }
          then: askHumanForAgent
      - needsAuth:
          when: ${ .status.state == "auth-required" }
          then: failAgentTask
      - terminalFailure:
          when: ${ .status.state == "failed" or .status.state == "rejected" or .status.state == "canceled" }
          then: failAgentTask
      - pollBudgetExhausted:
          when: ${ $context.polls >= 60 }
          then: cancelAgentTask
      - default:
          then: waitBeforePoll

- waitBeforePoll:
    wait: { seconds: 10 }
    then: pollAgentTask
```

`message/send` may return a Message immediately instead of a Task. Branch on
the normalized `resultKind` before entering this polling loop; never call
`tasks/get` with a null task ID. `then` back-jumps stay inside one scope, so
keep the whole loop in the same `do` list. The poll counter caps the loop; the
workflow `timeout` is the outer bound.

### Streaming

`message/stream` returns an array of `Task`, `Message`, `TaskStatusUpdateEvent`, and `TaskArtifactUpdateEvent` results. Use it when the agent supports streaming and the runtime supports long connections; the call still completes only when the stream ends, so it does not shorten the wait. Reduce with:

```yaml
output:
  as: >-
    ${ { state: (map(select(.kind == "status-update")) | last | .status.state // "unknown"),
         text: ([ .[] | select(.kind == "artifact-update") | .artifact.parts[] | select(.kind == "text") | .text ] | join("")) } }
```

### Push notifications

If the card has `capabilities.pushNotifications` and the runtime exposes a webhook that becomes a CloudEvent, register it and `listen` instead of polling:

```yaml
- registerCallback:
    call: a2a
    with:
      method: tasks/pushNotificationConfig/set
      agentCard: { endpoint: https://agent.example.com/.well-known/agent-card.json }
      parameters:
        taskId: ${ $context.agentTask.id }
        pushNotificationConfig:
          url: ${ $context.callbackUrl }        # runtime-provided webhook that emits com.example.a2a.task.updated.v1
          token: ${ $context.callbackToken }
- awaitAgentUpdate:
    listen:
      to:
        one:
          with: { type: com.example.a2a.task.updated.v1 }
          correlate: { taskId: { from: '${ .id }', expect: '${ $context.agentTask.id }' } }
    timeout: { after: { hours: 2 } }
    output: { as: '${ .[0] }' }
```
This is the most runtime-dependent option; document the webhook contract.

## Task states

| `status.state` | Meaning | Workflow action |
| --- | --- | --- |
| `submitted`, `working` | In progress | keep waiting |
| `input-required` | Agent needs input; `status.message` holds the question | human task, then `message/send` with `taskId` and `contextId` |
| `auth-required` | Agent needs credentials it does not have | fail or route to an operator; never paste secrets into a message |
| `completed` | Done; read `artifacts[]` | collect, validate, continue |
| `failed`, `rejected`, `canceled` | Terminal without result | business error via `raise`, or fallback branch |
| `unknown` | Not determinable | treat as failure after one retry |

## Artifacts and parts

Parts are `{ kind: text, text }`, `{ kind: file, file: { uri | bytes, mimeType, name } }`, `{ kind: data, data: {...} }`. Prefer asking agents for `data` parts with a schema you validate:

```yaml
output:
  as: '${ [ .artifacts[].parts[] | select(.kind == "data") | .data ] | first }'
  schema:
    format: json
    document:
      type: object
      required: [ summary, confidence ]
      properties:
        summary: { type: string }
        confidence: { type: number, minimum: 0, maximum: 1 }
```

Keep large files as URIs; do not copy bytes into `$context`.

## Multi-turn conversations

Store `contextId` (and `taskId` while a task is open) in `$context`. Every follow-up `message/send` includes them so the agent keeps its state. A new task for the same conversation reuses `contextId` and omits `taskId`.

## Failure handling

- RPC failures are `runtime` errors: wrap sends in `try` with a retry policy for `communication`/`runtime` with status 5xx, and make the send idempotent with a fixed `messageId`.
- Terminal agent states are not errors: map them to `use.errors` entries with domain types (`https://example.com/errors/agent-task-failed`, status 502 or 409) so callers can distinguish them.
- Always bound: task timeout on each call, poll cap, workflow timeout. Cancel abandoned tasks with `tasks/cancel` from the timeout branch when the agent supports it.

## Orchestrating several agents

| Shape | Build with |
| --- | --- |
| Pipeline (draft, then review, then finalise) | sequential `call: a2a` tasks passing `output` forward |
| Fan-out (parallel specialists) | `fork` with one branch per agent, `compete: false`, merge outputs in `output.as` |
| Race (first good answer wins) | `fork` with `compete: true` and per-branch timeouts |
| Evaluator loop | producer agent, evaluator (agent, MCP tool, or inference), `switch` on score, `then` back with an iteration cap |
| Coordinator delegating to sub-agents | one workflow per sub-agent (`run.workflow`) so each has its own timeout, retries, and audit |
| Human in the loop | human gate before applying any agent proposal that is hard to reverse |

Each agent call should have a narrow brief and a schema for the answer. Pass only what the agent needs (`input.from`) and strip what it does not (`output.as`).
