# Validation, updating, and review

## Validator

`scripts/validate_workflow.py` validates against the bundled OWS 1.0.3 JSON schema (`assets/workflow.schema.yaml`) and then lints. That file is the **published 1.0.3 release schema** at `https://open-workflow-specification.org/schemas/1.0.3/workflow.yaml`, bundled unmodified (plus a header comment) for offline use; it matches the `v1.0.3` git tag apart from `$id`. It is deliberately not a snapshot of the specification's `main` branch, which already accepts unreleased 1.0.4 constructs such as `try.catch.then`, inline `for.in` arrays, and the `schedule.read` setting. A workflow that validates here therefore validates against what a 1.0.3 runtime enforces, and `--schema-url` with the URL above checks the same document. The sha256 of the schema's non-comment lines is pinned in `scripts/upstream_sources.json` and tested; refresh both together when adopting a new release.

```bash
python3 scripts/validate_workflow.py workflow.yaml            # text report
python3 scripts/validate_workflow.py --format json *.yaml     # machine readable
python3 scripts/validate_workflow.py --strict workflow.yaml   # warnings fail the exit code
python3 scripts/validate_workflow.py --no-lint workflow.yaml  # schema only
python3 scripts/validate_workflow.py --schema-url https://open-workflow-specification.org/schemas/1.0.3/workflow.yaml workflow.yaml
```

Dependencies: `pyyaml` and `jsonschema` 4.18 or newer. If they are missing: `pip install pyyaml jsonschema`, or `uv run --with pyyaml --with jsonschema scripts/validate_workflow.py ...`.

Exit code 0 means no errors. Schema errors are reported with the most specific failing path first; because tasks are `oneOf` unions, a typo in a task key usually shows up as "unevaluated property" or "is not valid under any of the given schemas" at the task path. Fix the deepest path first and re-run.

The loader treats only `true`/`false` as booleans, so `schedule.on` survives. If the runtime uses a YAML 1.1 parser, quote `'on'`.

### Lint rules

| Rule | Severity | Meaning |
| --- | --- | --- |
| L001 | warning | `dsl` differs from the schema version |
| L002 | error | `version` or `dsl` not a string (unquoted number) |
| L003 | info | No `title`/`summary` |
| L004 | info | No workflow `input.schema` |
| L010 | warning | Task name is not camelCase |
| L011 | error | Duplicate task name in a scope |
| L012 | error | `then` targets a task outside the scope or that does not exist |
| L013 | error | More than one default `switch` case |
| L014 | info | `switch` without a default |
| L020 | warning | External call or container without a timeout |
| L021 | info | External call not inside `try` |
| L030 | warning | Literal credential or credential-like key value |
| L031 | error | `$secrets` outside `input.from` |
| L032 | warning | Secret not declared in `use.secrets` |
| L033 | warning | Unbalanced `${` |
| L050 | warning | `listen` without a timeout |
| L060 | error | `a2a` call has neither `agentCard` nor `server` |
| L061 | warning | `message/send` or `message/stream` without `message.parts` |
| L062 | warning | `tasks/get`, `tasks/cancel`, `tasks/resubscribe` without `parameters.id` |
| L063 | error | `mcp` method missing its required parameter (`name`, `uri`) |
| L064 | info | `mcp` call without `protocolVersion` |
| L065 | warning | `mcp` call without any timeout |
| L066 | info | `a2a` agent card uses the A2A 1.0 well-known path (`/.well-known/agent-card.json`); OWS speaks the 0.3 interface, so the card must advertise one |
| L067 | warning | `a2a` message uses A2A 1.0 shapes (`ROLE_*` roles or parts without `kind`) instead of the 0.3 surface OWS sends |
| L068 | warning | `mcp` `protocolVersion` is a stateless revision (`2026-07-28`) that has no `initialize` handshake |
| L069 | info | `mcp` `protocolVersion` is not a published MCP revision known to the linter |
| L070 | warning | Unreachable task |
| L100 | warning | Plain `http://` endpoint |
| L110 | info | Custom error type where a standard one may fit |

Other tooling: the TypeScript SDK (`npm install @openworkflowspec/sdk`) exposes `validate('Workflow', obj)`; the VS Code extension adds completion and diagram preview; `@openworkflowspec/diagram-editor` renders diagrams. The SDKs (Go, Java, .NET, Python, Rust, PHP, TypeScript) can also build definitions programmatically.

## Updating an existing workflow

1. Read the whole file and the validator report before changing anything. Note the current `version`, task names, emitted event types, and the input/output schemas: these are the public contract.
2. Classify the change:
   - **Patch**: internal fix, no contract change (retry tuning, endpoint path, expression bug).
   - **Minor**: additive (new optional input, new task, new emitted event, new branch).
   - **Major**: contract break (renamed or removed task that others `then` into or observe via lifecycle events, changed input/output schema, changed event type or payload, changed namespace or name).
3. Make the change in place, keeping the happy path order readable. Prefer adding tasks over rewriting; keep names stable.
4. Bump `document.version` accordingly. Update `summary` if behaviour, inputs, outputs, events, or secrets changed.
5. Re-validate. Compare before/after reports; a change must not introduce new errors and should not add warnings without a reason.
6. In the handover, list the contract changes and any migrations consumers need (new secrets, new events to publish, renamed tasks).

## Review rubric

Score each area, cite the JSON pointer of the finding, and propose the fix.

1. **Validity**: schema errors, lint errors.
2. **Intent**: does the task sequence implement the described process? Missing steps, wrong branch conditions, off-by-one loop bounds.
3. **Data contract**: schemas present and accurate; `input.from`/`output.as`/`export.as` do what the narrative claims; `$context` stays small; no secret leakage.
4. **Resilience**: timeouts, retries, catch filters, compensation, idempotency.
5. **Events**: correlation, timeouts on waits, versioned types, documented contracts.
6. **Portability**: only standard constructs; no runtime-specific keys outside `metadata`; pinned versions.
7. **Security**: credentials, TLS, guarded destructive operations, no expression evaluation of inputs.
8. **Readability**: naming, ordering, comments where the why is not obvious, `metadata.description` on complex tasks.

Deliver findings ordered by severity with a one-line summary per finding and the corrected YAML fragment when the fix is not obvious.
