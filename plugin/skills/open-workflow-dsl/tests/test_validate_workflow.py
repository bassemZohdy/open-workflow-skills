#!/usr/bin/env python3
"""Regression checks for OWS YAML loading and lint traversal."""

from __future__ import annotations

import importlib.util
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "open-workflow-dsl" / "scripts" / "validate_workflow.py"
SPEC = importlib.util.spec_from_file_location("validate_workflow", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class ValidateWorkflowTests(unittest.TestCase):
    def test_payload_control_words_are_not_walked_as_tasks(self) -> None:
        report = MODULE.Report("payload.yaml")
        MODULE.lint_pass(
            {
                "do": [{"emitPayload": {"set": {"value": {"do": [{"notATask": {"set": {}}}]}}}}],
            },
            report,
        )
        self.assertNotIn("L012", [finding.rule for finding in report.findings])

    def test_real_nested_task_scope_is_checked(self) -> None:
        report = MODULE.Report("nested.yaml")
        MODULE.lint_pass(
            {"do": [{"outer": {"do": [{"inner": {"set": {"value": "ok"}, "then": "missing"}}]}}]},
            report,
        )
        self.assertTrue(any(finding.rule == "L012" and "/do/0/outer/do/0/inner" in finding.path for finding in report.findings))

    def test_nested_endpoint_authentication_and_custom_function_references_fail(self) -> None:
        report = MODULE.Report("nested-references.yaml")
        MODULE.lint_pass(
            {
                "use": {"authentications": {}},
                "do": [{"request": {"call": "customFunction", "with": {"endpoint": {"uri": "https://example.test", "authentication": {"use": "missingPolicy"}}}}}],
            },
            report,
        )
        paths = {(finding.rule, finding.path) for finding in report.findings}
        self.assertIn(("L014", "/do/0/request/call"), paths)
        self.assertIn(("L014", "/do/0/request/with/endpoint/authentication/use"), paths)

    def test_exhaustive_switch_makes_sequential_tail_unreachable(self) -> None:
        report = MODULE.Report("switch.yaml")
        MODULE.lint_pass(
            {
                "do": [
                    {"route": {"switch": [{"approved": {"when": ".approved", "then": "end"}}, {"default": {"then": "exit"}}]}},
                    {"tail": {"set": {"value": "unreachable"}}},
                ],
            },
            report,
        )
        self.assertTrue(any(finding.rule == "L070" and "/do/1/tail" in finding.path for finding in report.findings))

    def test_duplicate_explicit_yaml_keys_are_rejected_with_location(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "duplicate.yaml"
            source.write_text("document:\n  title: first\n  title: second\n", encoding="utf-8")
            with self.assertRaises(MODULE.DuplicateKeyError) as context:
                MODULE.load_yaml(str(source))
            self.assertIn("line 3", str(context.exception))

    def test_yaml_merge_keys_remain_supported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "merge.yaml"
            source.write_text("defaults: &defaults\n  title: merged\ndocument:\n  <<: *defaults\n", encoding="utf-8")
            loaded = MODULE.load_yaml(str(source))
            self.assertEqual(loaded["document"]["title"], "merged")

    def test_reusable_function_task_receives_call_lint(self) -> None:
        report = MODULE.Report("function.yaml")
        MODULE.lint_pass(
            {"use": {"functions": {"broken": {"call": "mcp", "with": {"method": "tools/call", "parameters": {}}}}}},
            report,
        )
        self.assertTrue(any(finding.rule == "L063" for finding in report.findings))

    def test_secret_scope_and_declaration_cover_nested_and_bracket_forms(self) -> None:
        report = MODULE.Report("secrets.yaml")
        MODULE.lint_pass(
            {
                "use": {"secrets": []},
                "input": {"from": {"auth": "$secrets['token']"}},
                "do": [{"leak": {"set": {"value": "$secrets.token"}}}],
            },
            report,
        )
        rules = [finding.rule for finding in report.findings]
        self.assertIn("L032", rules)
        self.assertIn("L031", rules)

    def test_malformed_package_values_return_findings_without_crashing(self) -> None:
        report = MODULE.Report("malformed.yaml")
        MODULE.lint_pass({"document": {"title": "Malformed"}, "packages": {"broken": None}}, report)
        self.assertIsInstance(report.findings, list)

    def test_reusable_references_and_unconditional_jumps_are_checked(self) -> None:
        report = MODULE.Report("references.yaml")
        MODULE.lint_pass(
            {
                "use": {"timeouts": {"short": {}}, "retries": {"retryOnce": {}}, "authentications": {"api": {}}, "functions": {"known": {"set": {"" : ""}}}},
                "timeout": "missingWorkflowTimeout",
                "do": [
                    {"start": {"set": {"value": "ok"}, "then": "finish", "timeout": "missingTimeout", "retry": "missingRetry", "authentication": {"use": "missingAuth"}}},
                    {"skipped": {"set": {"value": "never"}}},
                    {"finish": {"call": "known"}},
                ],
            },
            report,
        )
        rules = [finding.rule for finding in report.findings]
        self.assertGreaterEqual(rules.count("L014"), 4)
        self.assertIn("L070", rules)

    def test_malformed_schema_is_a_tooling_error_in_json_mode(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            schema = Path(directory) / "bad.yaml"
            source = Path(directory) / "workflow.yaml"
            schema.write_text("type: [not-a-schema-type]\n", encoding="utf-8")
            source.write_text("document: {}\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = MODULE.main(["--schema", str(schema), "--format", "json", str(source)])
            self.assertEqual(result, 2)

    def test_base_and_all_agentic_examples_are_accepted(self) -> None:
        files = [ROOT / "open-workflow-dsl" / "assets" / "examples" / "order-fulfilment.yaml"]
        files.extend(sorted((ROOT / "open-workflow-agentic-steps" / "assets" / "examples").glob("*.yaml")))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = MODULE.main([str(path) for path in files])
        self.assertEqual(result, 0, output.getvalue())


    def test_bundled_schema_is_the_pinned_published_release_schema(self) -> None:
        import hashlib, json
        schema = ROOT / "open-workflow-dsl" / "assets" / "workflow.schema.yaml"
        manifest_path = ROOT.parents[1] / "scripts" / "upstream_sources.json"
        if not manifest_path.is_file():
            self.skipTest("upstream manifest is not part of an installed skill")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        source = next(item for item in manifest["sources"] if item["id"] == "ows-dsl")
        pinned = next(entry for entry in source["hashes"] if entry["file"].endswith("workflow.schema.yaml"))
        text = schema.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if not line.startswith("#")]
        self.assertEqual(hashlib.sha256(chr(10).join(lines).encode("utf-8")).hexdigest(), pinned["sha256"])
        self.assertIn("$id: https://open-workflow-specification.org/schemas/1.0.3/workflow.yaml", text)

    def test_constructs_added_after_1_0_3_are_rejected(self) -> None:
        header = "document: { dsl: '1.0.3', namespace: test, name: probe, version: '1.0.0' }" + chr(10)
        tail = "do:" + chr(10) + "  - noop:" + chr(10) + "      set: { ok: true }" + chr(10)
        cases = {
            "schedule-read": "schedule:" + chr(10) + "  on:" + chr(10) + "    one:" + chr(10) + "      with: { type: com.example.x.v1 }" + chr(10) + "  read: data" + chr(10),
            "catch-then": "do:"+chr(10)+"  - guarded:"+chr(10)+"      try:"+chr(10)+"        - probe:"+chr(10)+"            set: { ok: true }"+chr(10)+"      catch:"+chr(10)+"        errors: { with: { type: https://open-workflow-specification.org/spec/1.0.0/errors/runtime } }"+chr(10)+"        then: end"+chr(10),
        }
        for name, body in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "workflow.yaml"
                source.write_text(header + body + (tail if not body.startswith("do:") else ""), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(MODULE.main([str(source)]), 1)


if __name__ == "__main__":
    unittest.main()
