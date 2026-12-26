# Open Workflow Skills

Agent Skills for the [Open Workflow Specification](https://open-workflow-specification.org) (OWS) 1.0.3.

| Skill | Use it to |
| --- | --- |
| [`open-workflow-dsl`](plugin/skills/open-workflow-dsl/) | Create, review, and validate complete workflow files. It includes a validator. |
| [`open-workflow-agentic-steps`](plugin/skills/open-workflow-agentic-steps/) | Model steps done by people, A2A agents, MCP tools, or LLMs. |

For a complete workflow with such steps, use both and load `open-workflow-dsl` first.

## Install

In Claude Code:

```text
/plugin marketplace add bassemZohdy/open-workflow-skills
/plugin install open-workflow-skills@open-workflow-skills
```

Other agents that read the open `SKILL.md` format can use the folders in `plugin/skills/` directly. From a clone, with GitHub CLI:

```bash
for skill in open-workflow-dsl open-workflow-agentic-steps; do
  gh skill install . "$skill" --from-local --dir "$HOME/.agents/skills"
done
```

## Validator

`plugin/skills/open-workflow-dsl/scripts/validate_workflow.py` checks workflow files against the OWS schema and extra lint rules. It needs `pip install pyyaml jsonschema`.

The bundled `workflow.schema.yaml` is the published OWS 1.0.3 schema from the [specification project](https://github.com/open-workflow-specification/specification), which is also under Apache-2.0.

## Test

```bash
python -m pip install -r requirements-dev.txt
python scripts/check_skill_structure.py
python scripts/check_upstream.py --check-pins
python -m unittest discover -s scripts/tests
python -m unittest discover -s plugin/skills/open-workflow-dsl/tests
python -m unittest discover -s plugin/skills/open-workflow-agentic-steps/tests
```

## Where this comes from

These skills were moved here on December 26, 2026 from commit `c1dc45b` of a private repository, `ai-skills`. Change them here from now on.

Licensed under [Apache-2.0](LICENSE).
