#!/usr/bin/env python3
"""
Validate and lint Open Workflow Specification (OWS) workflow definitions.

Two passes:
  1. JSON Schema validation (Draft 2020-12) against the bundled OWS 1.0.3 schema
     (or --schema / --schema-url).
  2. Lint rules that catch portability, safety, and reachability problems the
     schema cannot express (unknown `then` targets, inline secrets, missing
     timeouts on external calls, `$secrets` outside input.from, ...).

Usage:
  python3 validate_workflow.py workflow.yaml [more.yaml ...]
  python3 validate_workflow.py --format json --strict workflows/*.yaml
  python3 validate_workflow.py --no-lint workflow.yaml          # schema only
  python3 validate_workflow.py --schema-url https://open-workflow-specification.org/schemas/1.0.3/workflow.yaml w.yaml

Dependencies: pyyaml, jsonschema>=4.18 (Draft 2020-12 + unevaluatedProperties).
  pip install pyyaml jsonschema        or        uv run --with pyyaml --with jsonschema validate_workflow.py ...

Exit codes: 0 = no errors, 1 = schema or lint errors (warnings too with --strict), 2 = usage/tooling error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass, asdict
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    print("Missing dependency: pyyaml (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

try:
    from jsonschema import Draft202012Validator, FormatChecker
    from jsonschema.exceptions import best_match
except ImportError:  # pragma: no cover
    print("Missing dependency: jsonschema>=4.18 (pip install jsonschema)", file=sys.stderr)
    sys.exit(2)

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SCHEMA = os.path.join(os.path.dirname(HERE), "assets", "workflow.schema.yaml")
SCHEMA_DSL_VERSION = "1.0.3"

EXTERNAL_CALLS = {"http", "openapi", "grpc", "asyncapi", "a2a", "mcp"}
TASK_KINDS = ("call", "do", "emit", "for", "fork", "listen", "raise", "run", "set", "switch", "try", "wait")
SECRET_KEY_RE = re.compile(r"(password|passwd|secret|token|api[_-]?key|authorization|client[_-]?secret|private[_-]?key)", re.I)
TOKEN_VALUE_RE = re.compile(r"^(xox[abposr]-|sk-[A-Za-z0-9]|ghp_|gho_|github_pat_|AKIA[0-9A-Z]{12,}|eyJ[A-Za-z0-9_-]{10,}\.|Bearer\s+\S{12,})")
PLACEHOLDER_RE = re.compile(r"^(\*{3,}|<[^>]+>|\{\{.*\}\}|\$\{.*\}|TODO|TBD|REDACTED|CHANGEME|\s*)$", re.I)
TASK_NAME_RE = re.compile(r"^[a-z][A-Za-z0-9]*$")
# Protocol facts checked 2026-11-06 (see open-workflow-agentic-steps/references).
# OWS 1.0.x `call: mcp` performs the session `initialize` handshake; the
# 2026-07-28 revision is stateless and removed it. OWS `call: a2a` speaks the
# A2A 0.3 JSON-RPC shapes (lowercase roles, parts with `kind`).
MCP_REVISIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28"}
MCP_STATELESS_REVISIONS = {"2026-07-28"}
A2A_V1_ROLES = {"ROLE_USER", "ROLE_AGENT"}
A2A_V1_CARD_SUFFIX = "/.well-known/agent-card.json"
SECRET_REF_RE = re.compile(r"\$secrets(?:\.([A-Za-z0-9_-]+)|\[['\"]([^'\"]+)['\"]\])")


# --------------------------------------------------------------------------- YAML loading
class OwsLoader(yaml.SafeLoader):
    """YAML 1.2-ish loader: only true/false are booleans, so `on:` (schedule) stays a string."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in seen
            except TypeError:
                duplicate = False
            if duplicate:
                line = key_node.start_mark.line + 1
                column = key_node.start_mark.column + 1
                raise DuplicateKeyError(f"duplicate YAML mapping key {key!r} at line {line}, column {column}")
            try:
                seen.add(key)
            except TypeError:
                pass
        return super().construct_mapping(node, deep=deep)


OwsLoader.yaml_implicit_resolvers = {
    k: [(t, r) for (t, r) in v if t != "tag:yaml.org,2002:bool"] for k, v in OwsLoader.yaml_implicit_resolvers.items()
}
OwsLoader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


class DuplicateKeyError(yaml.YAMLError):
    """Raised for duplicate explicit keys while preserving YAML merge keys."""


def load_yaml(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.load(fh, Loader=OwsLoader)


def load_schema(path: str | None, url: str | None) -> dict:
    if url:
        with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310
            text = resp.read().decode("utf-8")
        return yaml.load(text, Loader=OwsLoader) if url.endswith((".yaml", ".yml")) else json.loads(text)
    return load_yaml(path or DEFAULT_SCHEMA)


# --------------------------------------------------------------------------- findings
@dataclass
class Finding:
    file: str
    severity: str  # error | warning | info
    rule: str
    path: str
    message: str


class Report:
    def __init__(self, file: str):
        self.file = file
        self.findings: list[Finding] = []

    def add(self, severity: str, rule: str, path: str, message: str) -> None:
        key = (rule, path or "/")
        if any((f.rule, f.path) == key for f in self.findings):
            return
        self.findings.append(Finding(self.file, severity, rule, path or "/", message))

    def count(self, severity: str) -> int:
        return sum(1 for f in self.findings if f.severity == severity)


def jp(*parts: Any) -> str:
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts)


# --------------------------------------------------------------------------- schema pass
def schema_pass(doc: Any, validator: Draft202012Validator, rep: Report) -> bool:
    errors = sorted(validator.iter_errors(doc), key=lambda e: (-len(e.absolute_path), str(e.absolute_path)))
    if not errors:
        return True
    top = best_match(errors)
    rep.add("error", "SCHEMA", jp(*top.absolute_path), f"{top.message} (most specific failure)")
    seen = {jp(*top.absolute_path)}
    for err in errors:
        p = jp(*err.absolute_path)
        if p in seen or len(err.absolute_path) < 2:
            continue
        seen.add(p)
        msg = err.message if len(err.message) < 220 else err.message[:217] + "..."
        rep.add("error", "SCHEMA", p, msg)
        if len(seen) >= 8:
            break
    return False


# --------------------------------------------------------------------------- helpers
def task_kind(task: dict) -> str | None:
    for k in TASK_KINDS:
        if k in task:
            return k
    return None


def iter_task_lists(node: Any, path: tuple, in_try: bool = False):
    """Yield task scopes by following OWS task containers, not arbitrary data.

    A generic recursive walk previously interpreted payload objects such as
    ``set: {do: [{payload: ...}]}`` as executable task lists.  This walker is
    deliberately contract-aware: it enters only workflow-level ``do``,
    reusable functions, extension hooks, and task-control containers.
    """
    def is_task_list(value: Any) -> bool:
        return isinstance(value, list) and all(isinstance(item, dict) and len(item) == 1 for item in value)

    def visit_task(task: Any, task_path: tuple, nested_try: bool):
        if not isinstance(task, dict):
            return
        for key in ("do", "try", "before", "after"):
            value = task.get(key)
            if is_task_list(value):
                child_try = nested_try or key == "try"
                yield value, task_path + (key,), child_try
                for index, item in enumerate(value):
                    name, child = next(iter(item.items()))
                    yield from visit_task(child, task_path + (key, index, name), child_try)
        fork = task.get("fork")
        if isinstance(fork, dict) and is_task_list(fork.get("branches")):
            branches = fork["branches"]
            yield branches, task_path + ("fork", "branches"), nested_try
            for index, item in enumerate(branches):
                name, child = next(iter(item.items()))
                yield from visit_task(child, task_path + ("fork", "branches", index, name), nested_try)
        catch = task.get("catch")
        if isinstance(catch, dict):
            yield from visit_task(catch, task_path + ("catch",), nested_try)

    if not isinstance(node, dict):
        return
    for key in ("do", "before", "after"):
        value = node.get(key)
        if is_task_list(value):
            yield value, path + (key,), in_try
            for index, item in enumerate(value):
                name, task = next(iter(item.items()))
                yield from visit_task(task, path + (key, index, name), in_try)
    use = node.get("use")
    if isinstance(use, dict) and isinstance(use.get("functions"), dict):
        for fname, function in use["functions"].items():
            if isinstance(function, dict):
                yield [{fname: function}], path + ("use", "functions"), in_try
                yield from visit_task(function, path + ("use", "functions", fname), in_try)
    extensions = node.get("extensions")
    if isinstance(extensions, list):
        for index, extension in enumerate(extensions):
            if not isinstance(extension, dict):
                continue
            for name, definition in extension.items():
                if isinstance(definition, dict):
                    yield from visit_task(definition, path + ("extensions", index, name), in_try)


def walk(node: Any, path: tuple = ()):
    """Yield (path, key, value) for every mapping entry in the document."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield path, k, v
            yield from walk(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, path + (i,))


def then_targets(task: dict) -> list[tuple[str, Any]]:
    """All flow-directive values a task can emit, with the JSON pointer suffix they sit at."""
    out = []
    if "then" in task:
        out.append(("then", task["then"]))
    if isinstance(task.get("switch"), list):
        for i, case in enumerate(task["switch"]):
            if isinstance(case, dict):
                for cname, cdef in case.items():
                    if isinstance(cdef, dict) and "then" in cdef:
                        out.append((f"switch/{i}/{cname}/then", cdef["then"]))
    if isinstance(task.get("catch"), dict) and "then" in task["catch"]:
        out.append(("catch/then", task["catch"]["then"]))
    return out


def is_catalog_reference(value: Any) -> bool:
    return isinstance(value, str) and (":" in value or "@" in value)


# --------------------------------------------------------------------------- lint pass
def lint_pass(doc: Any, rep: Report) -> None:
    if not isinstance(doc, dict):
        return
    document = doc.get("document") if isinstance(doc.get("document"), dict) else {}

    # ---- document-level
    dsl = document.get("dsl")
    if isinstance(dsl, str) and dsl != SCHEMA_DSL_VERSION:
        rep.add("warning", "L001", "/document/dsl", f"dsl is '{dsl}'; the bundled schema is {SCHEMA_DSL_VERSION}. Confirm the target runtime supports this version.")
    for key in ("version", "dsl"):
        if key in document and not isinstance(document[key], str):
            rep.add("error", "L002", f"/document/{key}", f"document.{key} must be a quoted string (YAML parsed it as {type(document[key]).__name__}). Write version: '1.0.0'.")
    if not document.get("title") and not document.get("summary"):
        rep.add("info", "L003", "/document", "Add document.title and a Markdown document.summary so readers and tools can describe the workflow.")
    if "input" not in doc or not isinstance(doc.get("input"), dict) or "schema" not in doc["input"]:
        rep.add("info", "L004", "/input", "No workflow input.schema. Document the expected input; runtimes validate it and editors use it for suggestions.")
    has_wf_timeout = "timeout" in doc

    # ---- reusable components
    use = doc.get("use") if isinstance(doc.get("use"), dict) else {}
    declared_secrets = set(use.get("secrets") or []) if isinstance(use.get("secrets"), list) else set()
    reusable = {name: use.get(name) if isinstance(use.get(name), dict) else {} for name in ("functions", "timeouts", "retries", "authentications")}

    def check_reusable_reference(value: Any, namespace: str, path: str, label: str, *, require_when_undeclared: bool = True) -> None:
        if not isinstance(value, str) or not value or is_catalog_reference(value):
            return
        table = reusable[namespace]
        if table or require_when_undeclared:
            if value not in table:
                rep.add("error", "L014", path, f"{label} reference '{value}' is not declared in use.{namespace}.")

    # ---- per task-list checks (names, then targets, reachability, switch defaults)
    for tasks, lpath, _ in iter_task_lists(doc, ()):
        names: list[str] = []
        for i, item in enumerate(tasks):
            name = next(iter(item))
            if name in names:
                rep.add("error", "L011", jp(*lpath, i), f"Duplicate task name '{name}' in the same scope.")
            names.append(name)
            if not TASK_NAME_RE.match(str(name)):
                rep.add("warning", "L010", jp(*lpath, i), f"Task name '{name}' is not camelCase (spec examples use imperative camelCase names such as 'getPet', 'awaitApproval').")
        name_set = set(names)
        referenced: set[str] = set()
        terminal_after: set[int] = set()
        for i, item in enumerate(tasks):
            name, task = next(iter(item.items()))
            if not isinstance(task, dict):
                continue
            for suffix, target in then_targets(task):
                if not isinstance(target, str):
                    continue
                if target in ("continue", "exit", "end"):
                    if suffix == "then" and target in ("exit", "end"):
                        terminal_after.add(i)
                    continue
                if target not in name_set:
                    rep.add("error", "L012", jp(*lpath, i, name, *suffix.split("/")), f"then: '{target}' does not name a task in this scope (flow directives cannot cross scopes). Tasks here: {', '.join(names)}.")
                else:
                    referenced.add(target)
            if isinstance(task.get("switch"), list):
                defaults = [c for c in task["switch"] if isinstance(c, dict) and all(isinstance(d, dict) and "when" not in d for d in c.values())]
                if len(defaults) > 1:
                    rep.add("error", "L013", jp(*lpath, i, name, "switch"), "More than one default case (a case without 'when'). Only one is allowed.")
                if not defaults:
                    rep.add("info", "L014", jp(*lpath, i, name, "switch"), "No default case; when nothing matches the switch continues to the next task. Add an explicit default if that is not intended.")
        # Reachability is a graph, not just a sequential stop flag: an
        # unconditional jump can skip tasks, while loops remain reachable.
        by_name = {next(iter(item)): index for index, item in enumerate(tasks)}
        edges: dict[int, set[int]] = {index: set() for index in range(len(tasks))}
        for i, item in enumerate(tasks):
            task = next(iter(item.values()))
            if not isinstance(task, dict):
                if i + 1 < len(tasks): edges[i].add(i + 1)
                continue
            if isinstance(task.get("then"), str):
                target = task["then"]
                if target in by_name: edges[i].add(by_name[target])
                elif target == "continue" and i + 1 < len(tasks): edges[i].add(i + 1)
            else:
                for _suffix, target in then_targets(task):
                    if isinstance(target, str) and target in by_name: edges[i].add(by_name[target])
                switch_cases = [case_def for case in task.get("switch", []) if isinstance(case, dict) for case_def in case.values() if isinstance(case_def, dict)]
                switch_terminates = bool(switch_cases) and all(case.get("then") in ("end", "exit") for case in switch_cases)
                if i + 1 < len(tasks) and not switch_terminates: edges[i].add(i + 1)
        reachable_indices = {0} if tasks else set()
        pending = list(reachable_indices)
        while pending:
            current = pending.pop()
            for target in edges[current]:
                if target not in reachable_indices:
                    reachable_indices.add(target); pending.append(target)
        for i, item in enumerate(tasks):
            name = next(iter(item))
            if i not in reachable_indices:
                rep.add("warning", "L070", jp(*lpath, i, name), f"Task '{name}' is unreachable: no control-flow path reaches it from the first task in this scope.")

    # ---- per-task checks
    for tasks, lpath, in_try in iter_task_lists(doc, ()):
        for i, item in enumerate(tasks):
            name, task = next(iter(item.items()))
            if not isinstance(task, dict):
                continue
            tpath = jp(*lpath, i, name)
            kind = task_kind(task)
            has_timeout = "timeout" in task or has_wf_timeout
            if isinstance(task.get("timeout"), str):
                check_reusable_reference(task["timeout"], "timeouts", tpath + "/timeout", "timeout")
            if isinstance(task.get("retry"), str):
                check_reusable_reference(task["retry"], "retries", tpath + "/retry", "retry")
            auth = task.get("authentication")
            if isinstance(auth, str):
                check_reusable_reference(auth, "authentications", tpath + "/authentication", "authentication")
            elif isinstance(auth, dict) and isinstance(auth.get("use"), str):
                check_reusable_reference(auth["use"], "authentications", tpath + "/authentication/use", "authentication")
            if kind == "call":
                fn = task.get("call")
                if isinstance(fn, str) and fn not in EXTERNAL_CALLS and not is_catalog_reference(fn):
                    check_reusable_reference(fn, "functions", tpath + "/call", "function")
                with_ = task.get("with") if isinstance(task.get("with"), dict) else {}
                if fn in EXTERNAL_CALLS or (isinstance(fn, str) and fn not in EXTERNAL_CALLS):
                    if not has_timeout:
                        rep.add("warning", "L020", tpath, f"call '{fn}' has no timeout (task or workflow level). External calls should bound their wait; add timeout.after.")
                    if not in_try:
                        rep.add("info", "L021", tpath, f"call '{fn}' is not inside a try. Wrap external calls in try/catch with a retry policy when transient failures are possible.")
                if fn == "http":
                    ep = with_.get("endpoint")
                    uri = ep.get("uri") if isinstance(ep, dict) else ep
                    if isinstance(uri, str) and uri.startswith("http://") and "localhost" not in uri and "127.0.0.1" not in uri:
                        rep.add("warning", "L100", tpath + "/with/endpoint", "Plain http:// endpoint. Prefer https:// unless this is a local or mocked service.")
                    headers = with_.get("headers") if isinstance(with_.get("headers"), dict) else {}
                    for hk, hv in headers.items():
                        if isinstance(hv, str) and hv.lower().startswith("bearer ") and "${" not in hv:
                            rep.add("warning", "L030", tpath + f"/with/headers/{hk}", "Literal bearer token in headers. Use endpoint.authentication with a secret-backed policy instead.")
                if fn == "a2a":
                    m = with_.get("method")
                    params = with_.get("parameters")
                    if not with_.get("agentCard") and not with_.get("server"):
                        rep.add("error", "L060", tpath + "/with", "a2a call needs either agentCard (preferred, carries securitySchemes) or server.")
                    if m in ("message/send", "message/stream") and isinstance(params, dict):
                        msg = params.get("message")
                        if not isinstance(msg, dict) or not msg.get("parts"):
                            rep.add("warning", "L061", tpath + "/with/parameters", f"{m} should carry parameters.message.parts (kind: text | file | data).")
                    card = with_.get("agentCard") if isinstance(with_.get("agentCard"), dict) else {}
                    card_endpoint = card.get("endpoint")
                    card_uri = card_endpoint.get("uri") if isinstance(card_endpoint, dict) else card_endpoint
                    if isinstance(card_uri, str) and card_uri.rstrip("/").endswith(A2A_V1_CARD_SUFFIX):
                        rep.add("info", "L066", tpath + "/with/agentCard", "This is the A2A 1.0 well-known card path. OWS call: a2a speaks the 0.3 interface, so the card must list a 0.3 interface in supportedInterfaces (or the agent must serve the 0.3 JSON-RPC surface).")
                    message = params.get("message") if isinstance(params, dict) else None
                    if isinstance(message, dict):
                        parts = message.get("parts") if isinstance(message.get("parts"), list) else []
                        if message.get("role") in A2A_V1_ROLES or any(isinstance(part, dict) and "kind" not in part for part in parts):
                            rep.add("warning", "L067", tpath + "/with/parameters/message", "Message uses A2A 1.0 shapes (ROLE_* roles or parts without kind). OWS call: a2a sends the 0.3 JSON-RPC surface: role user|agent and parts with kind text|file|data.")
                    if m in ("tasks/get", "tasks/cancel", "tasks/resubscribe") and isinstance(params, dict) and "id" not in params:
                        rep.add("warning", "L062", tpath + "/with/parameters", f"{m} needs parameters.id (the agent task id, usually kept in $context).")
                if fn == "mcp":
                    m = with_.get("method")
                    params = with_.get("parameters")
                    transport = with_.get("transport") if isinstance(with_.get("transport"), dict) else {}
                    if m == "tools/call" and isinstance(params, dict) and "name" not in params:
                        rep.add("error", "L063", tpath + "/with/parameters", "tools/call requires parameters.name (the tool name) and usually parameters.arguments.")
                    if m in ("resources/read",) and isinstance(params, dict) and "uri" not in params:
                        rep.add("error", "L063", tpath + "/with/parameters", "resources/read requires parameters.uri.")
                    if m == "prompts/get" and isinstance(params, dict) and "name" not in params:
                        rep.add("error", "L063", tpath + "/with/parameters", "prompts/get requires parameters.name.")
                    if "protocolVersion" not in with_:
                        rep.add("info", "L064", tpath + "/with", "No protocolVersion; the runtime defaults to 2025-06-18. Pin it when the server requires a specific MCP version.")
                    elif isinstance(with_["protocolVersion"], str):
                        revision = with_["protocolVersion"]
                        if revision in MCP_STATELESS_REVISIONS:
                            rep.add("warning", "L068", tpath + "/with/protocolVersion", f"MCP revision {revision} is stateless and has no initialize handshake, which OWS 1.0.x runtimes perform. Use 2025-11-25 or 2025-06-18 unless the runtime documents stateless-MCP support.")
                        elif revision not in MCP_REVISIONS:
                            rep.add("info", "L069", tpath + "/with/protocolVersion", f"'{revision}' is not a published MCP revision known to this linter ({', '.join(sorted(MCP_REVISIONS))}); check for a typo.")
                    http = transport.get("http") if isinstance(transport.get("http"), dict) else None
                    if http:
                        ep = http.get("endpoint")
                        uri = ep.get("uri") if isinstance(ep, dict) else ep
                        if isinstance(uri, str) and uri.startswith("http://") and "localhost" not in uri and "127.0.0.1" not in uri:
                            rep.add("warning", "L100", tpath + "/with/transport/http/endpoint", "Plain http:// MCP endpoint. Prefer https://.")
                    if "timeout" not in with_ and not has_timeout:
                        rep.add("warning", "L065", tpath + "/with", "MCP call has no with.timeout or task timeout. Tool calls can hang; bound them.")
            if kind == "listen" and not has_timeout:
                rep.add("warning", "L050", tpath, "listen without a timeout can wait forever. Add timeout.after (and catch the timeout error to escalate) unless indefinite waiting is intended.")
            if kind == "run" and isinstance(task.get("run"), dict) and "container" in task["run"] and not has_timeout:
                rep.add("warning", "L020", tpath, "run.container has no timeout. Bound container executions.")
            if kind == "raise" and isinstance(task.get("raise"), dict) and isinstance(task["raise"].get("error"), dict):
                et = task["raise"]["error"].get("type", "")
                if isinstance(et, str) and "open-workflow-specification.org" not in et and "serverlessworkflow.io" not in et:
                    rep.add("info", "L110", tpath + "/raise/error/type", "Custom error type. Prefer a standard type (https://open-workflow-specification.org/spec/1.0.0/errors/{validation|configuration|expression|authentication|authorization|timeout|communication|runtime}) unless a domain-specific type is needed.")

    # ---- expression and secret checks over the whole document
    if isinstance(doc.get("timeout"), str):
        check_reusable_reference(doc["timeout"], "timeouts", "/timeout", "workflow timeout")
    for path, key, val in walk(doc):
        p = jp(*path, key)
        if key == "authentication":
            if isinstance(val, str):
                check_reusable_reference(val, "authentications", p, "authentication")
            elif isinstance(val, dict) and isinstance(val.get("use"), str):
                check_reusable_reference(val["use"], "authentications", p + "/use", "authentication")
        if isinstance(val, str):
            secret_matches = list(SECRET_REF_RE.finditer(val))
            if secret_matches:
                in_input_from = (key == "from" and path[-1:] == ("input",)) or any(path[index:index + 2] == ("input", "from") for index in range(len(path) - 1))
                if not in_input_from:
                    rep.add("error", "L031", p, "$secrets may only be referenced in an input.from expression. Move the secret into input.from and use the transformed input (.) in the task.")
                for match in secret_matches:
                    secret_name = match.group(1) or match.group(2)
                    if secret_name not in declared_secrets:
                        rep.add("warning", "L032", p, f"Secret '{secret_name}' is not declared in use.secrets.")
            if TOKEN_VALUE_RE.match(val):
                rep.add("warning", "L030", p, "Value looks like a real credential. Replace it with a secret reference or an authentication policy.")
            if isinstance(key, str) and SECRET_KEY_RE.search(key) and key not in ("use", "authentication") and "${" not in val and not PLACEHOLDER_RE.match(val) and len(val) >= 6:
                rep.add("warning", "L030", p, f"Key '{key}' holds a literal value. Reference a secret (use.secrets + input.from) or a reusable authentication policy instead of inlining credentials.")
            if val.count("${") != val.count("}") and "${" in val and val.count("${") > val.count("}"):
                rep.add("warning", "L033", p, "Unbalanced runtime expression braces.")


# --------------------------------------------------------------------------- main
def format_text(reports: list[Report]) -> str:
    lines = []
    order = {"error": 0, "warning": 1, "info": 2}
    for rep in reports:
        lines.append(f"== {rep.file}")
        if not rep.findings:
            lines.append("   OK: schema valid, no lint findings")
        for f in sorted(rep.findings, key=lambda f: (order[f.severity], f.path)):
            lines.append(f"   {f.severity.upper():7} {f.rule:6} {f.path}\n           {f.message}")
        lines.append(f"   -- {rep.count('error')} error(s), {rep.count('warning')} warning(s), {rep.count('info')} info")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="workflow YAML/JSON files")
    ap.add_argument("--schema", help=f"path to the OWS JSON schema (YAML or JSON). Default: {DEFAULT_SCHEMA}")
    ap.add_argument("--schema-url", help="fetch the schema from a URL instead (e.g. https://open-workflow-specification.org/schemas/1.0.3/workflow.yaml)")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--no-lint", action="store_true", help="run schema validation only")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors for the exit code")
    args = ap.parse_args(argv)

    try:
        schema = load_schema(args.schema, args.schema_url)
        if not isinstance(schema, dict):
            raise ValueError("schema root must be an object")
        Draft202012Validator.check_schema(schema)
    except Exception as exc:  # noqa: BLE001
        message = f"Cannot use schema: {exc}"
        if args.format == "json":
            print(json.dumps({"tooling_error": message}, indent=2))
        else:
            print(message, file=sys.stderr)
        return 2
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    reports: list[Report] = []
    for file in args.files:
        rep = Report(file)
        reports.append(rep)
        try:
            doc = load_yaml(file)
        except Exception as exc:  # noqa: BLE001
            rep.add("error", "YAML", "/", f"Cannot parse: {exc}")
            continue
        if doc is None:
            rep.add("error", "YAML", "/", "Empty document")
            continue
        schema_pass(doc, validator, rep)
        if not args.no_lint:
            try:
                lint_pass(doc, rep)
            except Exception as exc:  # noqa: BLE001
                rep.add("error", "LINT", "/", f"Lint pass aborted before completion: {exc!r}")

    if args.format == "json":
        print(json.dumps([asdict(f) for r in reports for f in r.findings], indent=2))
    else:
        print(format_text(reports))

    failed = any(r.count("error") for r in reports) or (args.strict and any(r.count("warning") for r in reports))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
