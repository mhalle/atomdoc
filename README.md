# AtomDoc

A schema-driven document model with a server-authoritative sync protocol:
a Python document and session (`python/`) and a TypeScript client library
with thin and thick clients (`typescript/`). The wire protocol both sides
implement is specified once, in [PROTOCOL.md](PROTOCOL.md). A client
holds the whole document or, with a scope of anchors, only the subtrees
it is working on ([partial replication](PROTOCOL.md#partial-replication)):
joining and every commit after then cost the size of the view.

| Directory | Package | Docs |
|---|---|---|
| `python/` | `atomdoc` | [README](python/README.md), [CHANGELOG](python/CHANGELOG.md) |
| `typescript/` | `atomdoc-ts` | [README](typescript/README.md), [CHANGELOG](typescript/CHANGELOG.md) |

Neither package is on PyPI or npm yet: each README says how to install
from this repository.

The two packages are versioned together: a release tags the repository
once (`vX.Y.Z`) for both. Tags from before the repositories were
joined are kept as `vX.Y.Z` (Python) and `ts-vX.Y.Z` (TypeScript).

## Development

```bash
(cd python && uv run pytest -q && uv run ruff check src tests benchmarks)
(cd typescript && npm ci && npx tsc --noEmit && npx vitest run)
```

The TypeScript suite includes end-to-end tests that start the Python
server from `python/` with `uv`, so both toolchains are needed to run it
in full. Performance sweeps: `python/benchmarks/bench.py` and
`BENCH=1 npx vitest run test/perf/bench.test.ts` under `typescript/`.

## Releasing

Both packages carry the same version. To release:

1. Set the version in `python/pyproject.toml` and `typescript/package.json`
   (then `npm install --package-lock-only` under `typescript/`), and turn
   each package's Unreleased changelog section into a dated one.
2. Commit, tag `vX.Y.Z`, push `master` and the tag. CI runs both suites.
   The tag is the release: people install from GitHub.
