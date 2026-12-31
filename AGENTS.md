# runic

Python 3.14 library for Cypher graph databases, as a uv workspace: `runic-py` at
the root (`runic.ogm`, `runic.migrate`) and `runic-rag` plus its plugins
`runic-openai`, `runic-anthropic`, `runic-local` and `runic-docling` in
`packages/`. All share one version. `runic.rag` finds plugins through entry
points and never names their code, defaults or variables.

## Before you write code

- Look up library, API and tool behavior in the docs (Context7 or a skill). If
  you can't confirm something, say so.
- For Python, load `python-coding` and `python-clean-code`. To add or move a
  module, or decide where logic or I/O belongs, also load `python-architecture`.
- This file and the repository win over a skill: release notes come from
  git-cliff, and `docs/` and `runic/` keep their layout unless asked.
- Shared skills come from the jenreh/agent-skills marketplace. Only skills
  specific to this project go in `.agents/skills/`.

## Workflow

1. Work test-first with `test-driven-development`: see the test fail for the
   expected reason, then make it pass. If an existing test fails, fix the code
   unless the test contradicts the intended behavior.
2. Keep diffs small. After a change across modules or with new classes or
   branching, run `code-simplifier`.
3. Update what the change affects: README, `docs/`, and the user skills in
   `skill/`. Tests only parse the snippets in `docs/` and check their `runic`
   imports, so run the ones that use a changed API.
4. Run `task format`, `task lint` (ruff, import contracts, ty) and `task test`
   (coverage at least 85%). Fix every finding.
5. For backend changes, also run `task test:integration:up` and
   `task test:integration`, with `RUNIC_TEST_BACKENDS` set.

Add dependencies with `uv add`.

## Commits and releases

- Commit only when asked. Branch names and commit format: CONTRIBUTING.md.
- Mark breaking changes with `!` and a `BREAKING CHANGE: <what breaks>` footer;
  no hook detects a missing one. Breaking means a user has to change something:
  a public name or signature, CLI command or option, setting, extra, or data
  stored by an older version.
- Before `task release:build`, run `task release:suggest` and show the user the
  version.
- Name CVE-driven dependency updates in the commit message.

## Security

- Pass values to Cypher as query parameters, never by string formatting.
- Bind ports to 127.0.0.1 unless a deployment needs more.
- In workflows, pass GitHub event data to `run:` through `env:`.
- Pin actions by SHA, tools and images by version, hooks by frozen SHA.
- `task security` audits dependencies and scans for secrets.

## Documentation

- `docs/` is the user site, `spec/docs/` the site for architects and developers.
  Link from the second to the first, never copy. Add new pages to the sidebar in
  that site's `pypress.json`.
- Both sites use relative image paths. All other Markdown uses
  `https://github.com/jenreh/runic/blob/main/<path>?raw=true`, so images also
  show on PyPI.
- Diagrams are SVG, in `docs/public/diagrams/` or `spec/docs/diagrams/`. Match
  the existing ones, then render and look at each one.
- Before adding a file to `spec/`, read `spec/README.md` for naming and indexes.
