# Fault tolerance

## Error model

Errors are RFC 7807 problem details: `type` (URI), `status` (HTTP-like integer), optional `title`, `detail`, and `instance` (JSON pointer to the task, set by the runtime). Uncaught errors fault the task and the workflow.

Standard types (`https://open-workflow-specification.org/spec/1.0.0/errors/...`):

| Suffix | Default status | Raised when |
| --- | --- | --- |
| `configuration` | 400 | Invalid definition or missing config |
| `validation` | 400 | Input, output, or context schema failure |
| `expression` | 400 | jq or template evaluation failed |
| `authentication` | 401 | Credentials rejected |
| `authorization` | 403 | Access denied, including unknown or inaccessible secrets |
| `timeout` | 408 | Task or workflow timeout |
| `communication` | 500 | Network, service unavailable, non-2xx (or non-3xx with `redirect`) responses |
| `runtime` | 500 | Everything else, including A2A and MCP call failures |

Define business errors once under `use.errors` with a domain URI and reuse them with `raise: { error: <name> }`.

## Decide per external interaction

For every `call`, `run`, `listen`, and long `wait` decide explicitly:

1. **Timeout**: task-level `timeout.after` sized to the dependency's SLA, plus a workflow-level `timeout` as the outer bound. Timeouts raise `timeout`/408, so they can be caught like any other error.
2. **Retry**: only for transient failures (`communication` 5xx, 429, `timeout`), only when the operation is idempotent or the target de-duplicates. Use exponential backoff with jitter and both an attempt and a duration limit.
3. **Catch and continue**: when the workflow can proceed without the result (optional enrichment, notifications). Record the failure in `$context` so later tasks and the output can report it.
4. **Catch and compensate**: undo earlier side effects (release reservation, refund) then `raise` or `end`.
5. **Fault**: let unknown errors propagate. Do not catch everything.

## Patterns

### Retry transient errors, then fall back

```yaml
use:
  retries:
    transient:
      delay: { seconds: 2 }
      backoff: { exponential: {} }
      jitter: { from: { milliseconds: 100 }, to: { milliseconds: 800 } }
      limit: { attempt: { count: 5 }, duration: { minutes: 3 } }
do:
  - getRate:
      try:
        - callRateService:
            call: http
            with:
              method: get
              endpoint: https://rates.example.com/v1/rate/{currency}
            timeout: { after: { seconds: 5 } }
      catch:
        errors:
          with: { type: https://open-workflow-specification.org/spec/1.0.0/errors/communication }
        when: ${ $error.status >= 500 or $error.status == 429 }
        retry: transient
        do:
          - useCachedRate:
              set: { rate: '${ $context.lastKnownRate }', stale: true }
```

Catch filters combine: `errors.with` (static match on type/status/title/detail/instance), `when` and `exceptWhen` (expressions with the error bound to `$error` or the `as` name).

### Compensation (saga)

```yaml
- fulfil:
    try:
      - reserveStock: { call: http, with: {...}, export: { as: '${ $context + { reservationId: .id } }' } }
      - chargeCard:   { call: http, with: {...} }
    catch:
      as: failure
      do:
        - releaseStock:
            if: ${ $context.reservationId != null }
            call: http
            with:
              method: delete
              endpoint: https://stock.example.com/reservations/{reservationId}
            input: { from: '${ { reservationId: $context.reservationId } }' }
        - failOrder:
            raise: { error: orderNotFulfilled }
```

### Business failure as an explicit error

```yaml
use:
  errors:
    orderNotFulfilled:
      type: https://shop.example.com/errors/order-not-fulfilled
      status: 409
      title: Order could not be fulfilled
```

### Human or callback wait with escalation

```yaml
- awaitApproval:
    try:
      - waitForDecision:
          listen: { to: { one: { with: { type: com.example.approval.decided.v1 }, correlate: { requestId: { from: '${ .requestId }', expect: '${ $context.requestId }' } } } } }
          timeout: { after: { days: 2 } }
          output: { as: '${ .[0] }' }
    catch:
      errors: { with: { type: https://open-workflow-specification.org/spec/1.0.0/errors/timeout } }
      do:
        - escalate: { emit: { event: { with: { source: https://shop.example.com/approvals, type: com.example.approval.escalated.v1, data: { requestId: '${ $context.requestId }' } } } } }
      then: awaitApproval        # loop back after escalating, or route elsewhere
```

**Flow directives do not cross scopes.** A task *inside* `try` (or inside any
`do`) can only `then:` a sibling in that same list — never a task in the outer
`do`. So you cannot put `then: <outerTask>` on the `listen` to say "on success,
go there". Two working shapes:

- **Fall through on success.** Leave the wait as the last task in the `try` and
  let declaration order carry the successful path into the next outer task.
  Order the outer `do` so the success task comes right after the `try` task, and
  reach the failure/branch tasks only by explicit `then` from a `switch`.
- **Route from the `catch`.** `then:` on the `catch` block *is* evaluated in the
  outer scope, so `then: awaitApproval` (retry), `then: someOuterTask` (reroute),
  or omitting `then` (fault) all work there.

### Idempotency

Pass a stable key (`$workflow.id` plus task name) as an idempotency header or body field on side-effecting calls so retries and re-runs do not duplicate work:

```yaml
headers: { Idempotency-Key: '${ $workflow.id + ":" + $task.name }' }
```

### Circuit breaking and rate limiting

Not in the DSL. Put them in the runtime, a gateway, or an extension (`use.extensions` with `extend: call` and a `before` task that checks a budget and `then: exit`s with a synthetic error).

## Timeouts checklist

- Workflow `timeout` set for anything that waits on humans, agents, or events.
- Every `call` and `run.container` has a task timeout or inherits a workflow one.
- `listen` and `wait` inside loops have bounds (`while`, `until`, task timeout).
- Timeouts on `fork` branches are per branch; the fork completes when all branches finish (or the first with `compete: true`).

## What not to do

- Do not retry non-idempotent operations blindly. Add an idempotency key or check state first.
- Do not swallow errors with an empty `catch`. At least record them in `$context` or emit an event.
- Do not encode error handling in `switch` on HTTP status when `output: content` already raises for non-success. Use `try`/`catch`.
- Do not use `raise` for control flow that `switch`/`then` can express.
