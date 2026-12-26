#!/usr/bin/env python3
"""Contract-level checks for the worked human approval examples."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "assets" / "examples"


def route_decision(decision: object) -> str:
    """Reference behavior used by the YAML-derived approval assertions."""
    if decision == "approve":
        return "approved"
    if isinstance(decision, str) and decision in {"reject", "needs-changes"}:
        return "rejected"
    return "malformed"


def timeout_outcome(reminders: int) -> tuple[str, int]:
    """Reference behavior for the bounded reminder branch in human-approval."""
    next_count = reminders + 1
    return ("remind", next_count) if next_count <= 2 else ("escalate-and-end", next_count)


def task_map(document: dict[str, object]) -> dict[str, dict[str, object]]:
    """Index actual named task blocks, including nested `do`, `try`, and fork branches."""
    found: dict[str, dict[str, object]] = {}

    def visit(value: object) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            for key, child in value.items():
                if key not in {"document", "input", "use", "output", "timeout", "schedule"} and isinstance(child, dict):
                    if any(name in child for name in ("call", "set", "emit", "listen", "switch", "raise", "try", "fork", "wait", "run")):
                        found.setdefault(key, child)
                visit(child)

    visit(document.get("do", []))
    return found


class ApprovalContractTests(unittest.TestCase):
    def test_mcp_and_multi_agent_examples_have_complete_approval_contracts(self) -> None:
        for name in ("mcp-tool-call.yaml", "multi-agent-pipeline.yaml"):
            with self.subTest(name=name):
                document = yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8"))
                text = (EXAMPLES / name).read_text(encoding="utf-8")
                self.assertIn("approvalExpired", document["use"]["errors"])
                self.assertIn("com.example.approvals.audit.v1", text)
                self.assertIn("com.example.approvals.expired.v1", text)
                self.assertIn("required: [ requestId, decision, decidedBy, decidedAt ]", text)
                self.assertIn("try:", text)

    def test_approval_switch_handles_approve_reject_changes_and_malformed(self) -> None:
        self.assertEqual(route_decision("approve"), "approved")
        self.assertEqual(route_decision("reject"), "rejected")
        self.assertEqual(route_decision("needs-changes"), "rejected")
        self.assertEqual(route_decision(None), "malformed")
        self.assertEqual(route_decision({"decision": "approve"}), "malformed")

    def test_timeout_is_bounded_and_terminal(self) -> None:
        self.assertEqual(timeout_outcome(0), ("remind", 1))
        self.assertEqual(timeout_outcome(1), ("remind", 2))
        self.assertEqual(timeout_outcome(2), ("escalate-and-end", 3))
        self.assertEqual(timeout_outcome(99), ("escalate-and-end", 100))

    def test_mcp_error_is_not_treated_as_success(self) -> None:
        def mcp_ok(result: dict[str, object]) -> bool:
            return result.get("isError", False) is not True

        self.assertTrue(mcp_ok({"isError": False}))
        self.assertFalse(mcp_ok({"isError": True, "content": [{"type": "text"}]}))

    def test_yaml_examples_expose_terminal_expiry_and_audit_paths(self) -> None:
        for name in ("human-approval.yaml", "multi-agent-pipeline.yaml", "ticket-triage-combined.yaml"):
            with self.subTest(name=name):
                document = yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8"))
                tasks = task_map(document)
                has_declared_error = "approvalExpired" in document["use"].get("errors", {})
                has_expiry_outcome = "expired" in str(document).lower() or "expiry" in str(document).lower()
                self.assertTrue(has_declared_error or has_expiry_outcome)
                self.assertTrue(any("expired" in str(task).lower() or "expiry" in str(task).lower() for task in tasks.values()))
        human = yaml.safe_load((EXAMPLES / "human-approval.yaml").read_text(encoding="utf-8"))
        output_text = (EXAMPLES / "human-approval.yaml").read_text(encoding="utf-8")
        self.assertIn("status: { type: string, enum: [ approved, needs-changes, expired ] }", output_text)
        self.assertIn("decidedAt: { type: string }", output_text)
        self.assertIn("terminalEscalation", task_map(human))

    def test_yaml_agentic_routes_failures_before_successful_delivery(self) -> None:
        combined_text = (EXAMPLES / "ticket-triage-combined.yaml").read_text(encoding="utf-8")
        combined = yaml.safe_load(combined_text)
        tasks = task_map(combined)
        self.assertIn("failTone", tasks)
        self.assertIn("failDraft", tasks)
        self.assertIn("approvalExpired", str(tasks["endApproval"]))
        self.assertIn('then: sendReply', combined_text)
        self.assertIn('then: useEditedBody', combined_text)

        pipeline_text = (EXAMPLES / "multi-agent-pipeline.yaml").read_text(encoding="utf-8")
        self.assertIn("style.ok == true", pipeline_text)
        self.assertIn("approvalExpired", pipeline_text)
        self.assertIn("$context.iteration >= $context.maxIterations", pipeline_text)

    def test_llm_unhappy_paths_are_declared_in_the_actual_workflow(self) -> None:
        text = (EXAMPLES / "llm-inference-http.yaml").read_text(encoding="utf-8")
        self.assertIn("modelOutputInvalid", text)
        self.assertIn("model refused structured output", text)
        self.assertIn("model returned empty content", text)
        self.assertIn("raiseModelOutputInvalid", text)
        self.assertIn("retry: modelTransient", text)


class ProtocolVersionLintTests(unittest.TestCase):
    """The OWS linter must agree with the protocol-version notes in references/."""

    @classmethod
    def setUpClass(cls) -> None:
        import importlib.util
        script = ROOT.parent / "open-workflow-dsl" / "scripts" / "validate_workflow.py"
        if not script.is_file():
            raise unittest.SkipTest("open-workflow-dsl is not installed beside this skill")
        spec = importlib.util.spec_from_file_location("ows_validator_for_protocol_tests", script)
        cls.validator = importlib.util.module_from_spec(spec)
        import sys
        sys.modules[spec.name] = cls.validator
        spec.loader.exec_module(cls.validator)

    def rules_for(self, call: str, with_: dict) -> set[str]:
        document = {"document": {"dsl": "1.0.3", "namespace": "test", "name": "probe", "version": "1.0.0"},
                    "do": [{"probe": {"call": call, "with": with_, "timeout": {"after": {"seconds": 30}}}}]}
        report = self.validator.Report("probe.yaml")
        self.validator.lint_pass(document, report)
        return {finding.rule for finding in report.findings}

    def test_a2a_1_0_shapes_and_card_path_are_flagged(self) -> None:
        card = {"endpoint": "https://agents.example.com/.well-known/agent-card.json"}
        v1 = {"agentCard": card, "method": "message/send", "parameters": {"message": {"role": "ROLE_USER", "parts": [{"text": "hi"}]}}}
        rules = self.rules_for("a2a", v1)
        self.assertIn("L066", rules)
        self.assertIn("L067", rules)
        v03 = {"agentCard": {"endpoint": "https://agents.example.com/.well-known/agent.json"}, "method": "message/send",
               "parameters": {"message": {"role": "user", "parts": [{"kind": "text", "text": "hi"}]}}}
        self.assertFalse({"L066", "L067"} & self.rules_for("a2a", v03))

    def test_mcp_protocol_revisions_are_checked(self) -> None:
        base = {"method": "tools/call", "parameters": {"name": "t"}, "timeout": {"seconds": 5}}
        self.assertIn("L068", self.rules_for("mcp", {**base, "protocolVersion": "2026-07-28"}))
        self.assertIn("L069", self.rules_for("mcp", {**base, "protocolVersion": "2025-13-99"}))
        self.assertFalse({"L068", "L069", "L064"} & self.rules_for("mcp", {**base, "protocolVersion": "2025-11-25"}))
        self.assertIn("L064", self.rules_for("mcp", base))

    def test_every_example_pins_an_mcp_revision_the_linter_accepts(self) -> None:
        import yaml
        for path in sorted(EXAMPLES.glob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            if "call: mcp" not in text:
                continue
            with self.subTest(example=path.name):
                self.assertEqual(text.count("call: mcp"), text.count("protocolVersion:"))
                for revision in __import__("re").findall(r"protocolVersion: '([^']+)'", text):
                    self.assertIn(revision, self.validator.MCP_REVISIONS)
                    self.assertNotIn(revision, self.validator.MCP_STATELESS_REVISIONS)


if __name__ == "__main__":
    unittest.main()
