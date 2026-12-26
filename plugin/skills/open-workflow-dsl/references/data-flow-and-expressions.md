# Data flow and runtime expressions

## The pipeline

Every workflow and every task passes data through the same stages. Design each task by answering "what comes in, what goes out, what must persist".

1. Workflow `input.schema` validates the raw input, then `input.from` transforms it. The result becomes the raw input of the first task and the initial `$context`.
2. Task `if` is evaluated on the raw task input. A skipped task outputs its raw input unchanged.
3. Task `input.schema` validates, then `input.from` transforms. The result is `$input` and the `.` root for every expression in the task definition.
4. The task executes and produces a raw output (HTTP content, agent result, event array, loop results, and so on).
5. Task `output.as` transforms the raw output; `output.schema` validates the transformed output. This is `$output` and the raw input of the next task.
6. Task `export.as` is evaluated on the transformed output and **replaces** `$context`; `export.schema` validates it.
7. The last task's transformed output goes through workflow `output.as` and `output.schema`.

Defaults are identity everywhere, so a workflow with no transforms simply threads each task's output into the next task's input.

## Where each argument is available

| Expression | Evaluated on | `$context` | `$input` | `$output` | `$secrets` | `$task` | `$workflow` | `$runtime` | `$authorization` |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Workflow `input.from` | raw workflow input | | | | yes | | yes | yes | |
| Task `if` | raw task input | yes | | | yes | yes | yes | yes | |
| Task `input.from` | raw task input | yes | | | yes | yes | yes | yes | |
| Task definition (`with`, `set`, `when`, ...) | transformed task input | yes | yes | | yes | yes | yes | yes | yes |
| Task `output.as` | raw task output | yes | yes | | yes | yes | yes | yes | yes |
| Task `export.as` | transformed task output | yes | yes | yes | yes | yes | yes | yes | yes |
| Workflow `output.as` | last transformed output | yes | | | yes | | yes | yes | |

`$secrets` is the exception to "available everywhere": the spec restricts it to `input.from`. Read a secret there and reference the resulting field in the task body:

```yaml
- callCrm:
    input:
      from: '${ . + { apiKey: $secrets.crmApiKey } }'
    call: http
    with:
      method: get
      endpoint: https://crm.example.com/customers/{customerId}
      headers: { X-Api-Key: '${ .apiKey }' }
    output:
      as: ${ del(.apiKey) }        # do not let the secret flow downstream
```

Descriptor fields worth knowing: `$workflow.id`, `$workflow.input` (raw), `$workflow.definition`, `$workflow.startedAt.iso8601`; `$task.name`, `$task.reference` (JSON pointer such as `/do/2/getPet`), `$task.input`, `$task.output`; `$runtime.name`, `$runtime.version`; `$authorization.scheme`, `$authorization.parameter`.

## Context discipline

- `$context` is the workflow's working memory. Keep it small and named: `export.as: ${ $context + { order: . } }`. Replacing it (`export.as: ${ . }`) is only right when the whole state is being reset.
- Prefer passing data task-to-task through outputs for linear flows; use `$context` when a value is needed several tasks later, across branches, or after a `listen`.
- Remove large payloads once consumed (`del(.rawResponse)`), and never export secrets.
- Loop iterations and fork branches read the same `$context`; exports inside them are runtime-serialised. Do not rely on cross-branch mutation order.

## jq idioms that come up constantly

| Intent | Expression |
| --- | --- |
| Merge into context | `${ $context + { customer: . } }` |
| Pick fields | `${ { id: .id, total: .amount } }` |
| First event of a listen | `${ .[0] }` |
| Safe navigation | `${ .customer.email // "unknown" }` |
| Sum | `${ [ .lines[].price ] | add }` |
| Filter | `${ [ .items[] | select(.status == "active") ] }` |
| Map | `${ .items | map({ sku: .sku }) }` |
| Interpolate strings | `${ "Order \(.id) for \(.customer.name)" }` |
| Exists | `${ .approvedBy != null }` |
| Loop variable | `${ $pet.id }`, `${ $index }` |
| Regex | `${ .email | test("@example\\.com$") }` |
| Date now (jq) | `${ now | todate }` |
| Env-independent boolean | `${ (.count // 0) > 3 }` |

Quote any expression containing `:` `#` `{` or starting with `*`/`&`/`!` so YAML does not misparse it: `as: '${ $context + { error: $error } }'`.

## Strict versus loose mode

`evaluate.mode` defaults to `strict`: only `${ ... }` is evaluated, everything else is a literal. Keep strict mode. Loose mode evaluates every string and falls back to the literal on failure, which hides typos and makes injection risks worse. The spec forbids runtimes from evaluating expression syntax found in input data; do not build workflows that expect them to.

## URI templates versus expressions

`endpoint: https://api.example.com/pets/{petId}` substitutes top-level properties of the transformed input (string, number, boolean, null only). For nested values or computed strings use an expression: `endpoint: '${ "https://api.example.com/pets/\(.order.petId)" }'`.

## Schemas

Attach `schema: { format: json, document: {...} }` (or `resource: { endpoint: ... }`) to workflow `input`/`output` and to tasks whose contract matters (service boundaries, human task payloads, agent results). Runtimes validate before transform (input) and after transform (output). Validation failures raise `https://open-workflow-specification.org/spec/1.0.0/errors/validation` with status 400.

## Event-driven input

When `schedule.on` triggers the workflow, the raw input is an **array** of the triggering events (`$workflow.input[0].data...`). Set `schedule.read: envelope` to receive CloudEvents context attributes as well.
