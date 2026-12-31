---
title: Testing
sources:
  - tests/_backends.py
  - tests/conftest.py
  - docker-compose.test.yml
  - taskfiles/Taskfile.qa.yml
  - .github/workflows/01_ci.yml
---

# Testing runic

How contributors test runic itself. Testing code that *uses* runic is covered in [OGM testing](https://runic.rehpoehler.de/en/latest/ogm/testing.html) and [migration testing](https://runic.rehpoehler.de/en/latest/migration/testing.html). Setup and quality gates are in [CONTRIBUTING.md](https://github.com/jenreh/runic/blob/main/CONTRIBUTING.md).

## Layout

| Path | Content |
| --- | --- |
| `tests/runic/ogm`, `migrate`, `rag` | Tests per package |
| `tests/_backends.py` | Registry of backends: one driver factory and teardown each |
| `tests/conftest.py` | Parametrised fixtures `graph_driver`, `migrate_context`, `migrate_adapter` |
| `tests/runic/test_docs_snippets.py` | Parses the Python blocks in `docs/` and checks their `runic` imports |
| `tests/evals` | Evaluation suite of the agent skills, not part of CI |

## Backends

`RUNIC_TEST_BACKENDS` is a comma-separated list and defaults to `falkordb`. A test that uses a fixture runs once per backend.

- FalkorDB runs embedded (`redislite`), with one server per test session and a new graph per test.
- Neo4j, Memgraph, ArcadeDB, Apache AGE and RelateDB run as containers from `docker-compose.test.yml`, with ports bound to `127.0.0.1`.
- Neptune is only reachable inside AWS. Its tests are skipped while the endpoint variables are unset.
- Connection overrides are documented at the top of `tests/_backends.py`.

## Commands

| Task | Runs |
| --- | --- |
| `task test` | pytest with coverage, including the embedded FalkorDB |
| `task test:unit` | tests without the `integration` marker |
| `task test:integration:up` and `:down` | start and remove the containers |
| `task test:integration` | tests with the `integration` marker on the selected backends |

## What CI checks

`01_ci.yml` checks commit messages, format, lint and types, and runs pytest with `RUNIC_TEST_BACKENDS=falkordb`. The add-on package has its own job. A change to another backend therefore needs a local run with containers.
