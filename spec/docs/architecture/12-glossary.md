---
type: glossary
sources:
  - packages/runic-rag/runic/rag/ontology/models.py
  - runic/ogm
---

# Glossary

## Terms
<!-- section: terms -->

### Adapter

An implementation of a port or protocol for one technology, for example one graph database.

### Backend

A graph database runic can talk to, selected by name in `create_driver()`.

### Chunk

A part of a document with its embedding. It was called "passage" before the rename on this branch.

### Content element

A paragraph, list, table or figure of a document, stored as a node between its section and its chunks. On the branch, not released.

### Content layer

The nodes `ContentDocument`, `ContentSection`, `ContentElement`, `ContentPage` and `Chunk` and the edges that keep their structure and order.

### Dialect

The object that writes backend-specific Cypher and names the features a backend lacks.

### Entity

A thing found in a document, stored as a node labelled `Entity` plus a type label.

### Identity map

The session's table from class and primary key to the loaded object, so that one node is one object.

### Ontology file

A YAML file that names entity types, attributes, relations and allowed type pairs.

### Port

A `typing.Protocol` that the core depends on.

### Revision

A migration script with an id, a parent and `upgrade()` and `downgrade()` functions.

### Snapshot

A copy of the whole graph, taken before a revision and restored if it fails.

### Unit of work

The changes a session collects and writes together.
