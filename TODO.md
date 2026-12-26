# TODO

Both skills were moved here on December 26, 2026, and their tests pass. Nothing is urgent. Tick a task only after its check passes.

## Next

- [ ] **OW-01** Update PyYAML to 6.0.5, on or after December 29, 2026 (the end of its 14-day waiting period). Dependabot should open the pull request. Skip 6.0.4: 6.0.5 fixes merge-key bugs that came with it. The full test suite already passed with 6.0.5 on Python 3.12 and 3.13 before the move.
  - **Done when** `requirements-dev.txt` says 6.0.5 and the tests pass on `main`.
- [ ] **OW-02** Review the external specs. The last review was on November 6, 2026. Run `python scripts/check_upstream.py` on a computer with open internet access; in the Claude cloud session of December 26 most of these sites were blocked, so it could not tell. Look for a new OWS release (1.0.4 was in development in November), MCP revision or A2A release.
  - **Done when** each finding is adopted or noted, and `reviewed` in `scripts/upstream_sources.json` has the new date.

## Later

- [ ] **OW-03** Test the skills on a model. So far only the validator, the examples and the structure have tests. It is not measured whether an agent loads the right skill or writes better workflows with it. Such runs can cost money, so the maintainer approves each one.
- [ ] **OW-04** Decide whether to publish a GitHub release for 0.1.0 and submit the plugin to stores. Only the install from GitHub in Claude Code is tested; the plugin has no Codex manifest yet.
