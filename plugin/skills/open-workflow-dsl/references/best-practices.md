# Best-practice checklist

Apply during authoring and review. Items marked **must** are spec requirements or portability blockers; the rest are strong defaults.

## Structure

- **must** `document.dsl`, `namespace`, `name`, `version` present, strings, matching the schema patterns.
- `document.title` and `summary` describe purpose, trigger, inputs, outputs, emitted and consumed events, required secrets, and external dependencies.
- One workflow per file; file named after the workflow (`order-fulfilment.yaml`). Long processes are split into subflows invoked with `run.workflow` and versioned independently.
- The `do` list reads top to bottom as the happy path. Branch bodies and error paths are nested or placed after the happy path, reached by `then`.
- Tasks are named with imperative camelCase verbs and are unique in their scope.
- Reusable authentication, retries, timeouts, errors, functions, and secrets are declared once under `use`.

## Data

- Workflow `input.schema` and `output.schema` are declared. Tasks at service and human boundaries declare schemas.
- `input.from` narrows what each task sees; `output.as` shapes what flows on; `export.as` stores only what later tasks need.
- Nothing large or sensitive is exported to `$context`.
- Expressions are `${ }` wrapped (strict mode), quoted when they contain YAML-significant characters.
- `$secrets` appears only in `input.from` and is stripped from outputs.
- URI templates are used only for top-level simple values; everything else is an expression.

## Interactions

- Every external call (`http`, `openapi`, `grpc`, `asyncapi`, `a2a`, `mcp`, custom functions, containers) has a timeout.
- Transient failures are retried with exponential backoff, jitter, and limits; non-idempotent calls carry an idempotency key.
- Authentication is a named policy (`use.authentications`), secret-backed; no literal tokens, passwords, or `Authorization` headers.
- Endpoints are `https://` unless local.
- OpenAPI/AsyncAPI documents are referenced by stable, versioned URIs.
- Custom functions are versioned (`name:1.2.0@catalog`) rather than pinned to `latest`.

## Control flow

- **must** `then` targets exist in the same scope; no cross-depth jumps.
- **must** at most one `switch` default case; every case has `then`.
- Loops (`for`, `then` back-jumps, listen `until`) have a termination bound.
- `fork.compete` is used deliberately; competing branches have their own timeouts.
- `exit` versus `end` is chosen consciously: `exit` leaves the current `do`/branch, `end` finishes the workflow.
- No unreachable tasks.

## Events

- Types are reverse-DNS and versioned; payloads documented.
- Every `listen` is correlated to the instance and has a timeout or a documented reason for none.
- `schedule.on` is used for entry points, `listen` for mid-flow waits.

## Fault tolerance

- Standard error types are used for technical failures; business failures use `use.errors` with domain URIs and meaningful `status`.
- `catch` blocks filter what they catch; nothing catches everything silently.
- Compensation is explicit when earlier tasks had side effects.
- Workflow-level `timeout` bounds long-running instances.

## Portability and operations

- Only standard tasks and functions are used; runtime-specific data lives under `metadata`.
- Script tasks use only ES2024 JavaScript or Python 3.13; anything else runs in a container with a pinned image tag.
- Container tasks set `lifetime.cleanup` (`always` or `eventually`) unless the container must persist.
- Secrets, catalogs, and endpoints are environment-neutral (no per-environment hostnames baked in; use catalogs, extensions, or runtime configuration).
- The file validates with the bundled validator with zero errors, and every remaining warning has a reason.

## Security

- Inputs are never evaluated as expressions (the spec forbids it; do not design around it).
- Destructive or costly operations (payments, deletions, agent tool calls flagged destructive) sit behind a `switch` guard or a human approval step.
- Emitted events and exported context contain no credentials or personal data beyond need.
- Extensions that mock or intercept calls are not shipped in production definitions.
