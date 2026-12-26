# Human tasks

OWS 1.0.3 has no human task type. The portable pattern is **request, wait, correlate**: the workflow publishes what it needs from a person, waits for an event that carries the decision, and correlates that event to the instance. A task-management or approval system (ticketing, inbox UI, chat bot, form) turns the request into a UI and publishes the decision as a CloudEvent. When such a system has an HTTP API, call it to create the task and still wait for the decision event.

## Contract

Define the two event types once and document them in the workflow `summary`:

```text
com.example.approvals.requested.v1      emitted by the workflow
  data: { requestId, kind, assignee | role, dueAt, payload, callbackHint }
com.example.approvals.decided.v1        emitted by the approval system
  data: { requestId, decision: approve | reject | needs-changes, comment, decidedBy, decidedAt, edits? }
```

`requestId` is the correlation key. Derive it from something stable: `'${ $workflow.id + ":" + $task.name }'` or a business key. It must be unique per wait, otherwise a later decision could satisfy an earlier listen.

## Single approver with deadline and escalation

```yaml
use:
  timeouts:
    approvalWindow: { after: { hours: 24 } }
  errors:
    approvalRejected:
      type: https://example.com/errors/approval-rejected
      status: 409
      title: Request rejected by approver
do:
  - prepareApproval:
      set:
        requestId: '${ $workflow.id + ":approveExpense" }'
        remindersSent: 0
      export:
        as: '${ $context + { requestId: .requestId, remindersSent: .remindersSent } }'

  - requestApproval:
      emit:
        event:
          with:
            source: https://example.com/workflows/expense-claims
            type: com.example.approvals.requested.v1
            subject: ${ $context.requestId }
            data:
              requestId: ${ $context.requestId }
              kind: expense-claim
              role: line-manager
              dueAt: ${ ($workflow.startedAt.epoch.seconds + 86400) | todate }
              payload: ${ $context.claim }

  - awaitDecision:
      try:
        - listenForDecision:
            listen:
              to:
                one:
                  with:
                    type: com.example.approvals.decided.v1
                  correlate:
                    requestId:
                      from: ${ .requestId }
                      expect: ${ $context.requestId }
            timeout: approvalWindow
            output:
              as: ${ .[0] }
              schema:
                format: json
                document:
                  type: object
                  required: [ requestId, decision, decidedBy ]
                  properties:
                    decision: { type: string, enum: [ approve, reject, needs-changes ] }
            export:
              as: '${ $context + { decision: . } }'
      catch:
        errors:
          with: { type: https://open-workflow-specification.org/spec/1.0.0/errors/timeout }
        do:
          - countReminder:
              set: { remindersSent: '${ $context.remindersSent + 1 }' }
              export:
                as: '${ $context + { remindersSent: .remindersSent } }'
          - escalateOrRemind:
              switch:
                - remind:
                    when: ${ $context.remindersSent < 2 }
                    then: sendReminder
                - default:
                    then: escalate
          - sendReminder:
              emit:
                event:
                  with:
                    source: https://example.com/workflows/expense-claims
                    type: com.example.approvals.reminded.v1
                    data: { requestId: '${ $context.requestId }', attempt: '${ $context.remindersSent }' }
              then: exit
          - escalate:
              emit:
                event:
                  with:
                    source: https://example.com/workflows/expense-claims
                    type: com.example.approvals.escalated.v1
                    data: { requestId: '${ $context.requestId }', to: senior-manager }
        then: awaitDecision

  - applyDecision:
      switch:
        - approved:
            when: ${ $context.decision.decision == "approve" }
            then: recordApproval
        - changes:
            when: ${ $context.decision.decision == "needs-changes" }
            then: requestChanges
        - default:
            then: reject

  - recordApproval:
      emit:
        event:
          with:
            source: https://example.com/workflows/expense-claims
            type: com.example.expense-claims.approved.v1
            data:
              requestId: ${ $context.requestId }
              approvedBy: ${ $context.decision.decidedBy }
              decidedAt: ${ $context.decision.decidedAt }
      then: end

  - requestChanges:
      set: { status: needs-changes, comment: '${ $context.decision.comment }' }
      then: end

  - reject:
      raise: { error: approvalRejected }
```

Points that matter:
- The `listen` is wrapped in `try` so the timeout becomes a branch, not a fault. The catch path loops back to `awaitDecision` (same scope) after reminding, then escalates. Reminder count lives in `$context`, so the loop terminates.
- `output.schema` validates the decision payload; a malformed event faults early with a validation error instead of a wrong branch later.
- After escalation the same listen continues to wait; if a hard stop is needed instead, `raise` a business error in the catch and drop `then`.

## Creating the task in an external system

When an approval system exposes an API, create the task first, then wait for the event. Keep the event as the completion signal; polling a task API from a workflow wastes resources and delays decisions.

```yaml
- createHumanTask:
    call: http
    with:
      method: post
      endpoint:
        uri: https://tasks.example.com/api/v1/tasks
        authentication: { use: taskServiceAuth }
      headers:
        Idempotency-Key: ${ $context.requestId }
      body:
        externalId: ${ $context.requestId }
        title: ${ "Approve expense claim \($context.claim.id)" }
        assigneeRole: line-manager
        form: { schemaRef: expense-approval-v1, data: '${ $context.claim }' }
        dueAt: ${ $context.dueAt }
    timeout: { after: { seconds: 15 } }
    export:
      as: '${ $context + { humanTaskId: .id } }'
```

## Multiple approvers

All must agree (dual control):

```yaml
listen:
  to:
    all:
      - with: { type: com.example.approvals.decided.v1, data: '${ .role == "finance" }' }
        correlate: { requestId: { from: '${ .requestId }', expect: '${ $context.requestId }' } }
      - with: { type: com.example.approvals.decided.v1, data: '${ .role == "compliance" }' }
        correlate: { requestId: { from: '${ .requestId }', expect: '${ $context.requestId }' } }
output:
  as: '${ { approved: all(.[]; .decision == "approve"), decisions: . } }'
```

Quorum (first N of M) uses `any` with `until` on the count, and a rejection short-circuit:

```yaml
listen:
  to:
    any:
      - with: { type: com.example.approvals.decided.v1 }
        correlate: { requestId: { from: '${ .requestId }', expect: '${ $context.requestId }' } }
    until: '${ ( [ .[] | select(.decision == "approve") ] | length ) >= 2 or any(.[]; .decision == "reject") }'
```

## Choice tasks and data entry

The same pattern carries any human input: the request payload describes the form (`schemaRef` or inline JSON schema), the decision event carries the filled data under `edits` or `form`. Validate with `output.schema` on the listen and export only the fields the workflow needs.

## Human input for an agent (`input-required`)

When an A2A task reaches `input-required`, treat the agent's question as the human task payload, then resume the agent with the answer:

```yaml
- askHumanForAgent:
    emit:
      event:
        with:
          source: https://example.com/workflows/research
          type: com.example.approvals.requested.v1
          data:
            requestId: '${ $context.requestId + ":" + $context.agentTask.id }'
            kind: agent-question
            payload: { question: '${ $context.agentTask.status.message }' }
- awaitHumanAnswer:
    listen: { ... correlate on the same requestId ... }
    timeout: { after: { hours: 8 } }
    output: { as: '${ .[0].form.answer }' }
- resumeAgent:
    call: a2a
    with:
      method: message/send
      agentCard: { endpoint: https://agent.example.com/.well-known/agent-card.json }
      parameters:
        message:
          taskId: ${ $context.agentTask.id }
          contextId: ${ $context.agentTask.contextId }
          parts: [ { kind: text, text: '${ . }' } ]
    then: pollAgentTask
```

## Suspend and resume

Runtimes may suspend a workflow (`suspended` status phase, `io.serverlessworkflow.workflow.suspended.v1`) while operators intervene. That is an operational control, not a modelling tool. Model human decisions explicitly with the request/wait/correlate pattern so the decision is data the workflow can act on and audit.

## Checklist

- Unique `requestId` per wait, stored in `$context`.
- Request event or task-creation call carries everything the person needs to decide: what, why, by when, with what options.
- `listen` correlates on `requestId`, validates the payload, has a timeout, and the timeout leads to reminder, escalation, or a business error.
- Loops are capped by a counter in `$context`.
- The decision, decider, and time are exported and emitted for audit.
- Destructive follow-up actions only run on the approved branch.
