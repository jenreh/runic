---
title: Adding a backend
sources:
  - runic/ogm/driver
  - runic/migrate/adapters
  - packages/runic-rag/runic/rag/graph/dialects.py
  - packages/runic-rag/runic/rag/core/config
  - tests/_backends.py
---

# Adding a backend

The order follows the layers in [backend portability](../architecture/08-backend-portability.md). RelateDB was added this way; `spec/13-relatedb-backend-prompt.md` is a worked example.

## Steps

1. **Driver.** Add `runic/ogm/driver/<name>.py` with a `GraphDriver` (`execute`, `close`, `dialect`). Add `begin`, `commit` and `rollback` if the database has transactions, and an async driver if it has one.
2. **Dialect.** Implement `GraphDialect` and list the missing features in `unsupported_features`. Refusing is better than sending Cypher the server cannot parse.
3. **Factory.** Register the name in `create_driver()` in `runic/ogm/driver/factory.py`.
4. **Migration adapter.** Extend `GraphAdapterBase` and register it in `create_adapter()`. The base class returns an empty live schema, so autogenerate creates everything until `read_live_schema()` is implemented. Declare `supports_snapshots()` only if a whole graph can be copied and restored. `fork()` must raise if there is no scratch graph, so that `runic test` refuses to touch live data.
5. **Schema inspection.** Implement the DDL methods and `get_existing_specs()` for `IndexManager`.
6. **RAG.** Add an entry in `packages/runic-rag/runic/rag/graph/dialects.py` (the brute-force entry is a valid start), and a settings class with `connection()` in `packages/runic-rag/runic/rag/core/config/database.py`. Register it in `packages/runic-rag/runic/rag/config/settings.py`: add the name to `backend` and a field for the class. Passwords are `SecretStr` without a default.
7. **Tests.** Register a factory in `tests/_backends.py` and a service in `docker-compose.test.yml`, bound to `127.0.0.1` and with a pinned image.
8. **Packaging and docs.** Add the dependency as an extra with `uv add`, extend the [feature matrix](https://runic.rehpoehler.de/en/latest/ogm/drivers.html) (`docs/ogm/drivers.md`), the README and the skills in `skill/`.

## Traps

- Engine-assigned ids differ: integers on FalkorDB and AGE, strings on Bolt backends. Never convert them.
- A backend without multiple labels needs emulation, as AGE does with a `_labels` property.
- Version node queries must exclude the version label of the adapter.
