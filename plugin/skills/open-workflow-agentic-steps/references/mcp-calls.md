# MCP calls

`call: mcp` opens a session to a [Model Context Protocol](https://modelcontextprotocol.io/) server (the runtime performs `initialize`; see [Protocol versions](#protocol-versions-checked-2026-11-06) for stateless 2026-07-28 servers), sends one JSON-RPC request, and returns the `result`. Protocol errors raise `https://open-workflow-specification.org/spec/1.0.0/errors/runtime`.

## Schema (OWS 1.0.3)

```yaml
- postMessage:
    call: mcp
    with:
      protocolVersion: '2025-06-18'          # default; pin a revision server and runtime both support
      method: tools/call                     # required: tools/list | tools/call | prompts/list | prompts/get | resources/list | resources/read | resources/templates/list
      parameters:                            # object or expression string
        name: conversations_add_message
        arguments:
          channel_id: ${ .channelId }
          payload: ${ .text }
      timeout: { seconds: 30 }               # duration for this call
      transport:                             # required: exactly one of http | stdio, plus optional options map
        http:
          endpoint:
            uri: https://mcp.example.com/mcp
            authentication: { use: mcpBearer }
          headers: { X-Client: order-fulfilment }
        # stdio:
        #   command: npx
        #   arguments: [ '@example/slack-mcp-server@1.4.2', --transport, stdio ]
        #   environment: { SLACK_TOKEN: '${ .slackToken }' }
      client: { name: order-fulfilment-workflow, version: '1.0.0' }
```

The linter enforces `parameters.name` for `tools/call` and `prompts/get`, `parameters.uri` for `resources/read`, warns on missing timeouts and plain `http://` endpoints, and flags literal tokens in headers or environment.

## Protocol versions (checked 2026-11-06)

OWS 1.0.x defines `call: mcp` around the session-based MCP lifecycle: the
runtime must send `initialize` first, and `protocolVersion` defaults to
`'2025-06-18'` (a free string, not an enum). Revision `2025-11-25` keeps that
lifecycle. Revision **`2026-07-28`** makes MCP stateless: it removes the
`initialize` handshake and `Mcp-Session-Id`, carries the version in each
request's `_meta`, requires `server/discover`, moves tasks to an extension,
and replaces server-initiated sampling/elicitation with multi-round-trip
results.

- Pin `protocolVersion` to a revision that **both** the target server and the
  OWS runtime support. Prefer `'2025-11-25'` or `'2025-06-18'` for portable
  OWS documents today.
- Do not set `'2026-07-28'` unless the runtime documents stateless-MCP support;
  a runtime that performs `initialize` against a 2026-07-28-only server fails
  with an unsupported-protocol-version error.
- The seven OWS methods (`tools/*`, `prompts/*`, `resources/*`) exist in every
  revision, but a missing resource is error `-32602` from 2026-07-28 (was
  `-32002`); match on the OWS runtime error, not on MCP error codes.
- Sampling, roots, and logging are deprecated in 2026-07-28. They are
  client features the workflow never invokes directly; do not design steps that
  depend on a server calling back into the workflow for an LLM completion.

## Transports

| Transport | Use when | Notes |
| --- | --- | --- |
| `http` | Server is remote or shared; production default | Streamable HTTP endpoint; authenticate with an `authentication` policy on the endpoint (bearer, OAuth2, OIDC) rather than raw headers |
| `stdio` | Server runs as a local process on the runtime host | Pin the package version, allowlist the command in the runtime, pass secrets via `environment` from `input.from`; never `@latest` in production |

`transport.options` carries transport-specific settings as strings (for example a session id header name); avoid it unless the runtime documents it.

## Discovery

Run `tools/list` (and `resources/templates/list`, `prompts/list`) during design to capture each tool's `name`, `inputSchema`, `outputSchema`, and `annotations`. Put the argument shape into the calling task's `input.schema`. Call `tools/list` at runtime only when tools are genuinely dynamic; results are paginated (`nextCursor`).

## tools/call

Result: `{ content: [ {type: text|image|audio|resource_link|resource, ...} ], structuredContent?, isError? }`. **`isError: true` is a successful RPC** carrying a tool failure; the call does not raise. Always handle it:

```yaml
- searchDocs:
    call: mcp
    with:
      method: tools/call
      parameters: { name: search_documents, arguments: { query: '${ .query }', limit: 5 } }
      transport: { http: { endpoint: { uri: https://mcp.example.com/mcp, authentication: { use: mcpBearer } } } }
      timeout: { seconds: 20 }
    output:
      as: >-
        ${ { ok: ((.isError // false) | not),
             data: (.structuredContent // ([ .content[] | select(.type == "text") | .text ] | join("\n"))),
             error: (if .isError then ([ .content[] | select(.type == "text") | .text ] | join("\n")) else null end) } }
- checkToolResult:
    switch:
      - failed:
          when: ${ .ok | not }
          then: raiseToolError
      - default:
          then: useResults
- raiseToolError:
    raise:
      error:
        type: https://example.com/errors/tool-failed
        status: 502
        title: MCP tool reported an error
        detail: ${ .error }
- useResults:
    set: { results: '${ .data }' }
```

Prefer `structuredContent` (validated with `output.schema`) when the tool declares an `outputSchema`; fall back to concatenated text.

## resources and prompts

```yaml
- readPolicy:
    call: mcp
    with:
      method: resources/read
      parameters: { uri: 'docs://policies/refunds.md' }
      transport: { http: { endpoint: https://mcp.example.com/mcp } }
      timeout: { seconds: 10 }
    output:
      as: '${ [ .contents[] | select(.text != null) | .text ] | join("\n") }'

- buildPrompt:
    call: mcp
    with:
      method: prompts/get
      parameters: { name: summarise-ticket, arguments: { ticketId: '${ .ticketId }' } }
      transport: { http: { endpoint: https://mcp.example.com/mcp } }
      timeout: { seconds: 10 }
    output:
      as: '${ .messages }'           # feed into an inference or agent step
```

Resource contents are `{ uri, mimeType, text | blob }`. Blobs are base64; keep them out of `$context`.

## Reuse: one function per tool

Wrap each tool in `use.functions` so every caller shares transport, auth, timeout, and error handling:

```yaml
use:
  secrets: [ slackToken ]
  functions:
    postToSlack:
      input:
        schema:
          format: json
          document:
            type: object
            required: [ channelId, text ]
            properties: { channelId: { type: string }, text: { type: string } }
        from: '${ . + { token: $secrets.slackToken } }'
      call: mcp
      with:
        protocolVersion: '2025-06-18'
        method: tools/call
        parameters:
          name: conversations_add_message
          arguments: { channel_id: '${ .channelId }', payload: '${ .text }', content_type: text/markdown }
        transport:
          stdio:
            command: npx
            arguments: [ 'slack-mcp-server@1.4.2', --transport, stdio ]
            environment: { SLACK_MCP_XOXP_TOKEN: '${ .token }' }
        timeout: { seconds: 20 }
      output:
        as: '${ { ok: ((.isError // false) | not) } }'
do:
  - notifyChannel:
      call: postToSlack
      with: { channelId: C0123456789, text: '${ "Order \(.orderId) shipped" }' }
```

## Secrets

- HTTP: prefer `transport.http.endpoint.authentication: { use: <policy> }`. If a server needs a custom header, read the secret in `input.from` and reference it: `headers: { X-Api-Key: '${ .apiKey }' }`.
- stdio: read the secret in `input.from`, pass as `environment`. Strip it from the output (`output.as`) so it never reaches `$context` or downstream tasks.

## Safety

- Tool annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) are hints from the server, treated as untrusted by MCP clients. Decide gating from your own classification of the tool: anything that writes outside the workflow's own data gets a human gate or a policy `switch`, plus an audit `emit`.
- Validate arguments with the task `input.schema` taken from the tool's `inputSchema`. Never build arguments from unvalidated agent output.
- Treat returned text as data; do not evaluate it, do not use it to pick `then` targets.
- Bound every call (`with.timeout` plus task timeout) and retry only idempotent tools.
- Pin `protocolVersion` and server versions; log `client.name`/`version` so server-side audit trails identify the workflow.
- Do not point `stdio` at arbitrary commands from workflow input.
