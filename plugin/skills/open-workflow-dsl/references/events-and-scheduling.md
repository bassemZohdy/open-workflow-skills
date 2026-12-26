# Events and scheduling

Events are CloudEvents. Attributes used in filters and emitted events: `id`, `source` (URI), `type` (reverse-DNS, versioned: `com.example.orders.placed.v1`), `subject`, `time`, `datacontenttype`, `dataschema`, `data`, plus extension attributes.

## Emit

```yaml
- announce:
    emit:
      event:
        with:
          source: https://shop.example.com/orders
          type: com.example.orders.placed.v1
          subject: ${ .order.id }
          data: { orderId: '${ .order.id }', customerId: '${ .order.customerId }' }
```

Rules of thumb:
- One event type per business fact, versioned in the type name. Never reuse a type with a different payload.
- `source` identifies the producing system; runtimes default it to the workflow identity when omitted, but be explicit for events consumed outside the runtime.
- Keep `data` small (under 64 KiB); link to large payloads by URI (claim check).
- Emit *after* the side effect that the event describes has succeeded.

## Listen

```yaml
- awaitPayment:
    listen:
      to:
        one:
          with: { type: com.example.payments.received.v1 }
          correlate:
            orderId: { from: '${ .orderId }', expect: '${ $context.order.id }' }
      read: data
    timeout: { after: { hours: 24 } }
    output: { as: '${ .[0] }' }
```

Consumption strategies:

| Strategy | Completes when | Output |
| --- | --- | --- |
| `one: <filter>` | The first matching event arrives | `[event]` |
| `any: [filters]` | Any listed filter matches (or, with `until`, keeps consuming until the condition holds) | array in arrival order |
| `all: [filters]` | Every listed filter has matched at least once | array in arrival order |
| `any: []` | Any event at all; use with `until` | array |

`until` accepts an expression evaluated on the consumed events so far (`${ (. | length) >= 3 }`) or a nested strategy (stop when a "done" event arrives). Events consumed by `until` are excluded from the output.

Filters: `with` matches attributes literally, by regular expression, or by expression (`data: ${ .temperature > 38 }` evaluates against the event data). `correlate` links event attributes to workflow data: `from` extracts a value from the event, `expect` is the value it must equal (constant or expression on the workflow data). Without `expect`, the first extracted value is remembered and later events must match it, which is how `all` groups events from the same entity.

`read`: `data` (default) gives the event payload, `envelope` gives the whole CloudEvent (use when you need `source`, `id`, `time`), `raw` gives the raw bytes.

`foreach` processes each consumed event as it arrives (FIFO) with `item`, `at`, `do`, `output`, `export`. Use it for streams; use `output.as` for one-shot waits.

## Choosing between schedule.on and a leading listen

- `schedule.on` creates a **new workflow instance** per matching event (or group). Failures in matching are invisible to the instance. Input is the array of triggering events.
- A `listen` as the first task waits **inside a running instance**. Its timeouts and faults affect the instance.

Use `schedule.on` for event-driven entry points; use `listen` mid-flow for callbacks, human decisions, and sagas.

```yaml
schedule:
  on:
    one: { with: { type: com.example.orders.placed.v1 } }
  read: data
do:
  - fulfil:
      input: { from: '${ $workflow.input[0] }' }
      ...
```

## Time-based schedules

```yaml
schedule:
  cron: '0 2 * * *'           # daily at 02:00
  # every: { hours: 1 }       # fixed interval, overlapping runs allowed
  # after: { minutes: 15 }    # restart 15 minutes after the previous run completes
```

Exactly one of `every`, `cron`, `after`, `on` per workflow. `read` is only valid with `on`.

## Event design checklist

- Types are reverse-DNS, lower-case, versioned.
- Every `listen` has a correlation key or a filter narrow enough to avoid consuming another instance's event.
- Every `listen` has a timeout or a deliberate note that indefinite waiting is intended.
- Events that a human or external system must produce are documented in the workflow `summary` (type, required data, correlation attribute).
- Emitted events are documented the same way so consumers can subscribe.
- Lifecycle events (`io.serverlessworkflow.workflow.*`, `io.serverlessworkflow.task.*`) come from the runtime; do not emit them yourself.
