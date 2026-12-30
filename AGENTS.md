# runic

Python library for Cypher graph databases: `runic.ogm` (object-graph mapper),
`runic.migrate` (schema migrations) and `runic.rag` (Graph-RAG). It is a uv workspace:
`runic-py` at the root, and `runic-rag`, `runic-openai`, `runic-anthropic`,
`runic-local` and `runic-docling` in `packages/`, all with the same version. The last
four are plugins with an import root (`src/runic_openai`) and a `configuration.py` of their
own: `runic.rag` finds them through entry points and never names their code, defaults or
variables.

## Skills

The shared skills come from the
[jenreh/agent-skills](https://github.com/jenreh/agent-skills) marketplace
(plugins `jenreh-core`, `jenreh-python` and `jenreh-tools`), which
`.claude/settings.json` enables. Don't copy them into this repository.

Skills that belong to this project live in `.agents/skills/`, so that several
agents can use them. `.claude/skills` is a symlink to that folder.

## Before you write code

- Never guess. If you are unsure about a library, API, tool or behavior, read
  the docs first (Context7 or a matching skill), because training data can be
  out of date. If you still can't confirm it, say so.
- Before you write, change or review Python, load the `python-coding` and
  `python-clean-code` skills. They hold this project's style and design rules.
- Before you add, move or restructure a package or module, or decide where logic
  or I/O belongs, also load the `python-architecture` skill. Keep the existing
  layout of `runic/`; restructure only when asked.
- Where a skill contradicts this file or the repository, this file and the
  repository win. In particular: Python is 3.14, release notes come from
  git-cliff, and the pages in `docs/` keep their current structure.

## Commands

- `task test`: pytest with coverage, keep it at 80% or more.
- `task format`, then `task lint` (ruff check and ty). Run both after a code
  change and fix every finding.
- `task test:integration:up`, then `task test:integration`: tests against real
  backends, selected with `RUNIC_TEST_BACKENDS`.
- Add dependencies with `uv add`, so uv.lock stays in step.

## Things the code doesn't tell you

- Branch names follow the branching strategy in CONTRIBUTING.md.
- No test checks the code snippets in `docs/`. When you change a public API,
  find the snippets that use it and run or compile them.
- `skill/runic-ogm/` and `skill/runic-migrate/` are the skills for users of the
  library. Update them when the public API changes.
- `/doc`needs to by in sync with the current implementation. Update as needed.

## Security

- No credentials or default passwords in code. `.env` stays local.
- Don't log secret values.
- Pass values to Cypher as query parameters, never by string formatting.
- Bind ports to 127.0.0.1 unless a deployment needs more.
- In workflows, pass GitHub event data to `run:` through `env:`, to prevent
  script injection.
- Pin actions by SHA, tools and images by version and hooks by frozen SHA.
- Name CVE-driven dependency updates in the commit message. `task security` runs
  the dependency audit and the secret scan.

## Documentation

- In Markdown, link every embedded file (images, diagrams and other assets) with
  its full GitHub URL, never with a relative path:
  `https://github.com/jenreh/runic/blob/main/<path>?raw=true`. The file then
  also shows outside the repository, for example on PyPI. Pages in `docs/` are
  the exception: they are a pypress site, so use relative paths there, and add
  each new page to the sidebar in `docs/pypress.json`.
- Draw diagrams as SVG files in `docs/` and embed them as images. Keep them
  professional, clean and high quality: a consistent grid, palette and font,
  readable labels, aligned connectors and no overlaps. Render each diagram and
  look at it before you commit it.

## Specifications

- Name a new file in `spec/` `NN-topic-kind.md`, for example
  `14-rag-document-structure-concept.md`. This doesn't apply to `spec/docs/`.
- `NN` is the next free number, so the files list in the order they were
  created. Don't renumber existing files.
- `topic` is lowercase words with hyphens. Leave out `runic`.
- `kind` says what the document is: `concept` (what to build and why),
  `implementation-plan` (steps, files to change, tests, state of the work),
  `docs-plan` (what documentation to write) or `prompt` (instructions for a
  coding agent).
- Add each new file to the tables in `spec/README.md` and `spec/docs/index.md`.
  Keep its state, such as implemented or superseded, there and not in the file
  name.

## Commits and releases

- Write Conventional Commits (`<type>(<scope>): <summary>`), because release
  notes and the version number come from them. A hook and CI check this.
- Mark every breaking change with `!` after the type and add a
  `BREAKING CHANGE: <what breaks>` footer, because the hook can't detect one
  from the diff. Breaking means a user has to change something: a public name or
  signature, a CLI command or option, a setting, an extra, or stored data that
  an older version wrote.
- Release with `task release:build`, which releases every package, see
  CONTRIBUTING.md. Run `task release:suggest` first
  and show the user the suggested version. Don't write release notes by hand.

## Working style

- Work test-driven for every new behavior and bug fix, using the
  `test-driven-development` skill. Write the test first, run it and see it fail
  for the expected reason, then write the code that makes it pass. A test that
  never failed doesn't show that it checks anything.
- If an existing test fails, fix the code unless the test contradicts the
  intended behavior.
- Keep diffs small. Update README, docs/ and the skill when behavior changes.
- After a complex change, such as one across several modules or with new classes
  or branching, always check whether the code can be simplified, using the
  `code-simplifier` skill. Simpler code is easier to review. Run `task test`
  again afterwards.
