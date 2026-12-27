# Installation

## Requirements

* Python 3.14 or newer
* A running graph database instance (see backend sections below)

The core `runic-py` package has no graph-driver dependency. Install only
the optional extra for the backend you use.

## Install from PyPI

```bash
# FalkorDB
uv add "runic-py[falkordb]"

# Neo4j
uv add "runic-py[neo4j]"

# Memgraph  (uses the Neo4j Bolt driver)
uv add "runic-py[memgraph]"

# ArcadeDB  (uses the Neo4j Bolt driver)
uv add "runic-py[arcadedb]"

# Apache AGE  (PostgreSQL extension, requires psycopg)
uv add "runic-py[age]"

# Amazon Neptune Database  (Bolt + SigV4 IAM auth)
uv add "runic-py[neptune]"

# Amazon Neptune Analytics  (HTTPS via boto3)
uv add "runic-py[neptune-analytics]"

# RelateDB  (uses the Neo4j Bolt driver)
uv add "runic-py[relatedb]"

# All backends at once
uv add "runic-py[all]"
```

### Available extras

| Extra | Package installed | Backend |
| --- | --- | --- |
| `falkordb` | `falkordb` | FalkorDB |
| `neo4j` | `neo4j` | Neo4j |
| `memgraph` | `neo4j` (Bolt) | Memgraph |
| `arcadedb` | `neo4j` (Bolt) | ArcadeDB |
| `age` | `psycopg[binary]` | Apache AGE (PostgreSQL) |
| `neptune` | `neo4j` (Bolt) + `botocore` | Amazon Neptune Database |
| `neptune-analytics` | `boto3` | Amazon Neptune Analytics |
| `relatedb` | `neo4j` (Bolt) | RelateDB |
| `all` | all of the above | every supported backend |

Verify the installation:

```bash
runic --help
```

You should see the runic help text listing all available commands.

## Database server licences

runic connects to a database server that you run or rent. The licence of runic and of
its client libraries does not cover that server. Check the server licence before you
use it in your company, especially if you offer the database to others as a service.

| Server | Licence |
| --- | --- |
| [FalkorDB](https://github.com/FalkorDB/FalkorDB/blob/main/LICENSE) | SSPL-1.0 or AGPL-3.0, your choice. Older releases can differ |
| [Neo4j](https://neo4j.com/licensing/) | Community Edition: GPL-3.0. Enterprise Edition: commercial |
| [Memgraph](https://github.com/memgraph/memgraph/blob/master/LICENSE) | Community: Business Source License 1.1. Enterprise: Memgraph Enterprise License |
| [ArcadeDB](https://github.com/ArcadeData/arcadedb/blob/main/LICENSE) | Apache-2.0 |
| [Apache AGE](https://github.com/apache/age/blob/master/LICENSE) | Apache-2.0 |
| [RelateDB](https://github.com/relatedb/relate/blob/main/LICENSE) | Apache-2.0 |
| Amazon Neptune | Managed AWS service under the AWS terms |

SSPL and the Business Source License are not open source licences as the Open Source
Initiative defines them. `falkordblite`, used for testing below, runs an embedded
FalkorDB server. This table is a hint, not legal advice. It was checked in December 2026.

## FalkorDB

Start a local FalkorDB instance with Docker:

```bash
docker run -p 6379:6379 falkordb/falkordb
```

For integration testing without an external server, install
[falkordblite](https://pypi.org/project/falkordblite/):

```bash
uv add --dev falkordblite
```

See [migration/testing](./migration/testing.md) for how to use the embedded server in your test suite.

## Neo4j

Start a local Neo4j instance with Docker:

```bash
docker run -p 7474:7474 -p 7687:7687 neo4j:latest
```

## Memgraph

Memgraph speaks the Bolt protocol, so the `memgraph` extra installs the
Neo4j driver:

```bash
docker run -p 7687:7687 memgraph/memgraph
```

## ArcadeDB

ArcadeDB also exposes a Bolt endpoint. The `arcadedb` extra installs the
Neo4j driver. `GeoLocation` fields need ArcadeDB 26.10.1 or later (see
[Upgrading to 0.8.0](./upgrading-0.8.0.md)):

```bash
docker run -p 2480:2480 -p 2424:2424 -p 7687:7687 arcadedata/arcadedb
```

## Apache AGE

Apache AGE is a PostgreSQL extension. The `age` extra installs
`psycopg[binary]`:

```bash
docker run -p 5432:5432 -e POSTGRES_PASSWORD=postgres apache/age
```

## RelateDB

RelateDB publishes no server image. Install the
[`relate` binary](https://relatedb.ai/docs/get-started/install/) and serve a
store over Bolt:

```bash
relate serve --database ./graph --bolt 7687
```

The server prints the token for user `relate` on first start. A runic checkout
can also build a throwaway in-memory server, without authentication, published on
`localhost:7689`:

```bash
docker compose -f docker-compose.test.yml up -d --wait relatedb
```

See [Supported Drivers](./ogm/drivers.md#relatedb) for the limits.

## Amazon Neptune

Neptune has **no Docker image** — both variants are AWS-managed services, and
Neptune Database is VPC-only (reachable via an in-VPC deployment, VPN, or
bastion). Connect with your cluster endpoint or graph identifier:

```python
from runic.ogm import create_driver

# Neptune Database (Bolt, SigV4 IAM auth by default)
driver = create_driver(
    "neptune",
    endpoint="my-cluster.cluster-xxxx.eu-central-1.neptune.amazonaws.com",
    region="eu-central-1",
)

# Neptune Analytics (HTTPS, AWS credentials from the environment)
driver = create_driver("neptune_analytics", graph_id="g-abc123xyz")
```

See [Supported Drivers](./ogm/drivers.md#amazon-neptune-database) for
authentication details and per-variant limitations.

## Development install

Clone the repository and install all dev dependencies:

```bash
git clone https://github.com/jenreh/runic
cd runic
task init
```
