# Task and component reference (OWS DSL 1.0.3)

Condensed from `dsl-reference.md`. Property tables list only what authors set; runtime-only fields are omitted. `R` marks required.

## Workflow document

```yaml
document:            # R
  dsl: '1.0.3'       # R  semver string
  namespace: sales   # R  ^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$
  name: order-fulfilment  # R same pattern
  version: '1.2.0'   # R  semver string
  title: Order fulfilment
  summary: |         # Markdown
    ...
  tags: { team: commerce }
  metadata: {}
input:               # optional: schema + from
  schema: { format: json, document: { type: object, ... } }
  from: ${ .order }
use:                 # reusable components
  authentications: { name: { basic|bearer|digest|oauth2|oidc: ... } }
  catalogs: { name: { endpoint: { uri: ... } } }
  errors: { name: { type: ..., status: ..., title: ..., detail: ... } }
  extensions: [ { name: { extend: call|all|..., when: ..., before: [...], after: [...] } } ]
  functions: { name: <task definition> }
  retries: { name: { delay: {...}, backoff: {...}, limit: {...}, jitter: {...} } }
  secrets: [ name, ... ]
  timeouts: { name: { after: {...} } }
do: [ ... ]          # R  ordered list of single-key maps {taskName: task}
timeout: { after: { minutes: 30 } }   # or a name from use.timeouts
output: { schema: {...}, as: '${ ... }' }
schedule: { every|cron|after|on: ..., read: data|envelope|raw }
evaluate: { language: jq, mode: strict|loose }
```

## Properties every task accepts

| Property | Purpose |
| --- | --- |
| `if` | Expression on the raw task input; skipped tasks pass their raw input through as output |
| `input.schema`, `input.from` | Validate then transform the raw input; result is `$input` and `.` inside the task |
| `output.schema`, `output.as` | Transform then validate the raw output; result feeds the next task |
| `export.schema`, `export.as` | Replace `$context` with the expression result (evaluated on transformed output) |
| `timeout` | `{ after: duration }` or a name from `use.timeouts` |
| `then` | `continue` (default), `exit`, `end`, or a task name **in the same list**. A task inside `try`/`do` cannot `then:` an outer task — fall through by declaration order, or put `then:` on the enclosing block (a `catch`'s `then` runs in the outer scope). |
| `metadata` | Free-form map; the only place for runtime- or tool-specific data |

## call

`call: <function>` with `with: { ... }`. Built-in functions every runtime must support: `http`, `openapi`, `grpc`, `asyncapi`, `a2a`, `mcp`. Anything else is a custom function: a name from `use.functions`, `name:version@catalog`, or a URI to a `function.yaml`.

### call: http

```yaml
- getPet:
    call: http
    with:
      method: get                                  # R
      endpoint: https://petstore.swagger.io/v2/pet/{petId}   # R string (URI template) or { uri, authentication }
      headers: { Accept: application/json }
      query: { status: available }
      body: { ... }
      output: content        # raw | content (default) | response
      redirect: false        # true treats 300-399 as success
```
`{petId}` interpolates a top-level property of the transformed input (RFC 6570 simple expansion only). Use `${ }` for anything deeper.

### call: openapi

```yaml
- findPets:
    call: openapi
    with:
      document: { endpoint: https://petstore.swagger.io/v2/swagger.json }   # R externalResource
      operationId: findPetsByStatus                                          # R
      parameters: { status: available }
      authentication: { use: petStoreOAuth2 }
      output: content
      redirect: false
```

### call: grpc

```yaml
- greet:
    call: grpc
    with:
      proto: { endpoint: file://app/greet.proto }      # R
      service: { name: GreeterApi.Greeter, host: localhost, port: 5011, authentication: {...} }  # name, host R
      method: SayHello                                  # R
      arguments: { name: '${ .user.preferredDisplayName }' }
```

### call: asyncapi

```yaml
- publishGreeting:
    call: asyncapi
    with:
      document: { endpoint: https://fake.com/docs/asyncapi.json }   # R
      operation: greet          # AsyncAPI v3 (use `channel` for v2.6)
      server: { name: greetingsServer, variables: { environment: dev } }
      protocol: http            # used to pick a server when `server` is absent
      message: { payload: {...}, headers: {...} }        # publish...
      # subscription:                                      # ...or consume
      #   filter: ${ . == $workflow.input.chat.roomId }
      #   consume: { amount: 5, for: { seconds: 10 } }    # amount | while | until, optional for
      #   foreach: { item: message, at: index, do: [...], output: {...}, export: {...} }
      authentication: { use: brokerAuth }
```
Exactly one of `channel`/`operation`, and exactly one of `message`/`subscription`.

### call: a2a and call: mcp

Schema shapes are in `open-workflow-agentic-steps/references/a2a-calls.md` and `mcp-calls.md`. Minimal forms:

```yaml
- askAgent:
    call: a2a
    with:
      method: message/send                    # R, enum of A2A JSON-RPC methods
      agentCard: { endpoint: https://agent.example.com/.well-known/agent-card.json }  # or server:
      parameters:
        message: { parts: [ { kind: text, text: '${ .prompt }' } ] }
- callTool:
    call: mcp
    with:
      method: tools/call                      # R
      parameters: { name: search, arguments: { q: '${ .query }' } }
      transport: { http: { endpoint: https://mcp.example.com/mcp } }   # R  http | stdio
      timeout: { seconds: 30 }
```

### call: custom function

```yaml
use:
  functions:
    validateEmail:
      input: { schema: { format: json, document: { type: object, required: [ emailAddress ] } } }
      run: { script: { language: js, code: "..." } }
do:
  - checkEmail:
      call: validateEmail
      with: { emailAddress: '${ .userEmail }' }
  - log:
      call: log:1.0.0@global          # from use.catalogs.global
      with: { message: hello }
```

## do

```yaml
- processOrder:
    do:
      - reserveStock: { call: http, with: {...} }
      - chargeCard: { call: http, with: {...} }
    then: exit          # optional; ends this scope only
```

## fork

```yaml
- raiseAlarm:
    fork:
      compete: true               # default false: output is an array in branch order
      branches:
        - callNurse: { call: http, with: {...} }
        - callDoctor: { call: http, with: {...} }
```

## for

```yaml
- checkEachPet:
    for:
      each: pet          # variable name, default item ($pet)
      in: ${ .pets }     # expression or inline array
      at: index          # default index ($index)
    while: ${ $context.budget > 0 }
    do:
      - inspect:
          call: http
          with:
            method: get
            endpoint: https://vet.example.com/pets/{id}
```
Inside the loop `$pet` and `$index` are expression arguments. The loop output is the array of per-iteration transformed outputs.

## switch

```yaml
- routeOrder:
    switch:
      - electronic: { when: '${ .orderType == "electronic" }', then: processElectronic }
      - physical:   { when: '${ .orderType == "physical" }',   then: processPhysical }
      - default:    { then: handleUnknown }       # at most one case without `when`
```
`then` is required on every case and must name a task in the same scope (or `continue`/`exit`/`end`).

## try / catch

```yaml
- fetchWithRetry:
    try:
      - getPet: { call: http, with: {...} }
    catch:
      errors: { with: { type: https://open-workflow-specification.org/spec/1.0.0/errors/communication, status: 503 } }
      as: err                 # variable name, default error
      when: ${ $err.status >= 500 }
      exceptWhen: ${ $err.detail | test("permanent") }
      retry:                  # inline policy or a name from use.retries
        delay: { seconds: 2 }
        backoff: { exponential: {} }     # constant | linear | exponential
        jitter: { from: { milliseconds: 100 }, to: { milliseconds: 500 } }
        limit: { attempt: { count: 5, duration: { minutes: 2 } }, duration: { minutes: 10 } }
      do:
        - recordFailure: { set: { failed: true }, export: { as: '${ $context + { failed: true } }' } }
      then: continue          # flow after the catch path
```

## listen

```yaml
- awaitDecision:
    listen:
      to:
        one:                              # one | any | all
          with: { type: com.example.approval.decided.v1 }
          correlate:
            requestId: { from: '${ .requestId }', expect: '${ $context.request.id }' }
      read: data                          # data (default) | envelope | raw
    foreach: { item: evt, at: i, do: [...], output: {...}, export: {...} }
    timeout: { after: { days: 3 } }
```
Output is always an array of consumed events (use `output.as: ${ .[0] }` for a single event). `any: []` listens to everything; pair with `until` (expression or nested strategy). Events consumed by `until` are not part of the output.

## emit

```yaml
- announceOrder:
    emit:
      event:
        with:
          source: https://shop.example.com/orders     # R URI or expression
          type: com.example.orders.placed.v1            # R reverse-DNS, versioned
          subject: ${ .order.id }
          datacontenttype: application/json
          data: { orderId: '${ .order.id }', total: '${ .order.total }' }
```
`id` and `time` are generated by the runtime when omitted.

## raise

```yaml
- rejectOrder:
    raise:
      error:                     # or a name from use.errors
        type: https://open-workflow-specification.org/spec/1.0.0/errors/validation
        status: 400
        title: Invalid order
        detail: ${ "Order \(.order.id) has no lines" }
```
Standard types: `configuration` 400, `validation` 400, `expression` 400, `authentication` 401, `authorization` 403, `timeout` 408, `communication` 500, `runtime` 500, all under `https://open-workflow-specification.org/spec/1.0.0/errors/`.

## run

```yaml
- buildImage:
    run:
      container:
        image: docker.io/library/alpine:3.20   # R
        command: sh -c "echo $1"
        arguments: [ hello ]
        stdin: ${ . }
        environment: { LOG_LEVEL: info }
        ports: { 8080: 80 }
        volumes: { /data: /mnt/data }
        lifetime: { cleanup: eventually, after: { minutes: 30 } }   # always | never | eventually
        pullPolicy: ifNotPresent
      # script: { language: js|python, code: "..." | source: { endpoint: ... }, arguments: [...], environment: {...}, stdin: ... }
      # shell:  { command: "...", arguments: [...], environment: {...}, stdin: ... }
      # workflow: { namespace: ..., name: ..., version: '1.0.0', input: {...} }
    await: true              # false = fire and forget, output is the task input
    return: stdout           # stdout | stderr | code | all | none
```
Script languages are fixed: JavaScript ES2024 and Python 3.13.x. Anything else runs in a container.

## set

```yaml
- prepare:
    set:                      # object with expressions, or a single expression string
      customerId: ${ .order.customer.id }
      total: ${ [ .order.lines[].price ] | add }
```

## wait

```yaml
- coolDown:
    wait: { seconds: 30 }     # or 'PT30S'
```

## Durations

Object form `{ days, hours, minutes, seconds, milliseconds }` or ISO 8601 string (`PT2H15M`). Expressions that evaluate to ISO 8601 are allowed where the reference says so.

## Authentication policies

```yaml
use:
  secrets: [ crmCredentials, apiToken, idpClient ]
  authentications:
    crmBasic:  { basic: { use: crmCredentials } }          # secret holds { username, password }
    apiBearer: { bearer: { use: apiToken } }                # secret holds { token }
    idpOAuth2: { oauth2: { use: idpClient } }               # secret holds the whole oauth2 configuration below
    idpOAuth2Inline:                                        # inline form; client.secret must then come from runtime configuration, never a literal
      oauth2:
        authority: https://idp.example.com/realms/shop     # R
        grant: client_credentials                          # R authorization_code | client_credentials | password | refresh_token | urn:ietf:params:oauth:grant-type:token-exchange
        client: { id: workflow-runtime, authentication: private_key_jwt, assertion: '${ .clientAssertion }' }
        scopes: [ api ]
        audiences: [ crm ]
        endpoints: { token: /oauth2/token }
    idpOidc: { oidc: { use: idpClient } }
```
Every policy (`basic`, `bearer`, `digest`, `oauth2`, `oidc`) accepts either its inline properties or `{ use: <secret> }`, where the secret contains those same properties. Prefer the secret form for anything with a credential. Reference policies with `authentication: { use: apiBearer }` on endpoints, documents, and calls.

## Extensions

```yaml
use:
  extensions:
    - auditEveryCall:
        extend: call                # call | composite | emit | for | listen | raise | run | set | switch | try | wait | all
        when: ${ $task.call == "http" }
        before: [ { logStart: { emit: {...} } } ]
        after:  [ { logEnd: { emit: {...} } } ]
```
A `then: exit` inside `before` bypasses the extended task and returns the injected output (mocking).
