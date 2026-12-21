# Changelog

All notable changes to this project will be documented in this file.

## [0.8.1] - 2026-12-21

Install fixes.

### Fixed

- Queries work with `jsonpath-rfc9535` 2.x, whose function-extension API
  changed; a fresh install of 0.8.0 resolved to it and every `select`,
  `locate` and path edit raised `ModuleNotFoundError`. The requirement is
  now `>=2.2,<3`. Results are unchanged; the wording of errors for
  malformed queries differs.
- `import atomdoc` works without the `server` extra. It raised
  `ImportError` on a plain `pip install atomdoc`, because the WebSocket
  transport imported `websockets` when the package loaded. Now only
  constructing a `WebSocketTransport` needs it, and its error says how to install it.

### Changed

- The install instructions use GitHub: atomdoc is not on PyPI.

## [0.8.0] - 2026-09-19

Finding things in a document, and a way for a model to change them.

### Added

- `doc.select(query)` runs an RFC 9535 JSONPath query and returns the
  matching nodes in document order, each once. The query sees the
  document as `to_json()` does — fields as keys, defaults included,
  child slots as arrays — plus `$id` and `$type` on every node, with
  references as node IDs so they survive moves. `deref(ref, 'field')`,
  a function extension, reads a field of the referenced node, following
  references out of the queried subtree. A query that reaches a plain
  value raises `TypeError` rather than returning something that is not
  a node; a malformed one, `ValueError`. `doc.dump_selected(query,
  depth)` anchors `dump_scope` at the selection, so a query names the
  part of a document a scoped client or a model receives. Cost is
  linear: about 13 ms for a narrow query over 10,000 nodes, 50 ms for a
  whole-document filter.
- `node=` on `select`, `dump_selected`, `dump` and `to_json` takes a
  node or its ID and makes it `$`. It never falls back to the root: an
  unknown ID raises `LookupError`, and a deleted, unattached or foreign
  node raises `ValueError` — including a node from a restored copy,
  which shares this document's IDs, so the check is identity, not ID.
- `doc.locate(query)` returns `Location`s, the units an edit acts on: a
  node, a whole field of a node, or a node's child slot. A match inside
  a field's value is located as that field with the rest of the path in
  `inner` and `settable` false, because a field is only ever written
  whole; `$id` and `$type` are never settable. Each `Location` carries
  the field's tier.
- `atomdoc.editing`, tools for a model to read and change a document.
  `read_view(doc, path)` returns what a JSONPath finds: nodes with their
  fields, labels for what their references name, and children to a
  depth. `apply_edits(doc, ops)` applies `set`, `add`, `remove`,
  `insert`, `move` and `delete` in one transaction, all of it or none.
  `describe_schema(doc)` is the schema at 1.3 KB. `DocumentEditor` does
  all three over a `DocumentStore`, with a version on every result.
  Failures are `EditError`: a stable code, a message saying what to
  change, and the details needed to change it. A write matches exactly
  one place unless `expect` says otherwise; `if_current` and `version`
  refuse an edit decided on content that has changed; a node something
  still references cannot be deleted, and the error lists the references
  to clear. `examples/mcp_editor.py` serves a project plan over MCP.

### Changed

- **`jsonpath-rfc9535` is a base dependency.** It was briefly an
  optional `query` extra, on the reasoning that queries were a side
  feature and the package pulls in compiled `regex` and
  `iregexp-check`. The edit layer addresses everything by path — even an
  op that names a node by ID compiles `$` — so the extra gated most of
  what a model-facing install is for. The extra is gone; it was never
  part of a release. The import stays lazy, so `import atomdoc` does not
  load `regex` in a process that never queries.
- `create_node`'s `node_cls` is positional-only, so a node type with a
  field named `node_cls` can be created with `create_node(T,
  node_cls=...)` instead of failing with "got multiple values for
  argument".

### Fixed

- **Model instances entered a document unvalidated.** Pydantic accepts
  an instance of the right class without looking inside it, and
  `model_copy(update=...)` and `model_construct(...)` both build
  instances it never validated: a `Color` with `r='x'` or `r=999` made
  that way was stored and committed, through assignment, `create_node`
  and a node snapshot, alone or nested. The frozen boundary itself held
  — `r` still could not be set on its own — but an invalid whole value
  got in. Field adapters are now `ValueAdapter`: every model instance in
  a value is validated again by its own class, inside out, before the
  field's type checks the whole. Values without a model instance take
  the path they took before. Assigning one frozen `Color` costs 5.1 µs
  rather than 3.2; a list of twenty, 45 µs rather than 7.

## [0.7.0] - 2026-09-16

Documents that outlive the process: a swappable store. Released in step
with atomdoc-ts 0.7.0.

### Added

- `DocumentStore`, a protocol for keeping documents between runs: opaque
  bytes under a caller-composed key (`read`, `get`, `head`, `put`,
  `touch`, `delete`, `keys`, `list`, `aclose`), so the envelope around
  `doc.dump()` belongs to the application. `put(if_match=token)` is a
  compare-and-set that raises `StaleWrite` when another writer saved
  first, and `if_match=ABSENT` creates only if absent; `ttl` expires an
  entry, and `touch(key, ttl)` renews it without changing its token, so a
  lease can be kept alive while the holder still compare-and-sets. Keys
  are case-sensitive paths checked by `check_key` (prefixes by
  `check_prefix`); failures are `StoreError`s (`DocumentNotFound`,
  `StaleWrite`, `CapabilityError`, `InvalidKey`, `ValueTooLarge`,
  `StoreUnavailable`, `StoreClosed`).
- Three backends: `MemoryStore` (the reference implementation),
  `FileStore` (one file per document in a directory, replaced atomically,
  locked across processes with `flock`), and `SqliteStore` (WAL, with
  metadata apart from bodies so `head` and `touch` do not touch a large
  document). Both on-disk stores provide `purge()` to reclaim expired
  entries; reads never delete.
- `StoreCapabilities`: what a backend promises (atomic put, durability,
  expiry, compare-and-set, write-unique tokens, consistent listing, size
  and retention limits). Asking for something a store does not claim
  raises `CapabilityError`; claims that cannot hold together are refused
  when the capabilities are built. `StoreBase` validates every call
  before a backend sees it.
- A conformance suite for backends (`tests/store_conformance.py`) that
  asserts exactly what a store claims, including durability from a fresh
  interpreter. Built against two adversarial reviews: twenty deliberately
  wrong backends, all caught, and attacks on the real ones (crashes,
  concurrent processes, hostile keys, damaged files).
- `examples/local_storage.py`, a to-do list kept on disk, with autosave, a
  conflict between two writers, and an expiring scratch document; and a
  Storage section in the README.

## [0.6.0] - 2026-09-11

Partial replication: a client may hold part of a document. Released in
step with atomdoc-ts 0.6.0.

### Added

- Partial replication, server side. A client that connects with
  `?partial=1` receives the schema and then sends a `scope` message
  (`{anchors: [{id, depth?}], ref}`); it is answered with a partial
  `snapshot` (`partial: true`, `stubs`, `anchors`) holding the subtrees
  under its anchors, with stubs (`[id, type, null]`) for their
  ancestors, the children past a depth bound, and the targets of
  references held by full nodes. Every later commit is projected onto
  what the client holds: state for full nodes only, ordered operations
  with `prev`/`next` rewritten to the nearest siblings the client has
  in place, and four new operations for visibility changes (`[3, id]`
  becomes a stub, `[4, id]` leaves the view with its subtree,
  `[5, id, type]` is now a detached stub, `[6, id]` a stub in the tree
  fills with the state that follows); an insert may name a detached
  stub the client holds, which places it. Operations are emitted in an
  order whose preconditions hold on the client at each step: deletes,
  arrivals top-down, moves, exits, state. A later `scope` message is
  answered with a `scope_ack` carrying the delta from the old view to
  the new; a whole-document client may narrow the same way; one scope
  request at a time per client. A request touching a node the client
  does not hold in full, or inserting a node that exists, is refused
  with `out_of_scope` and answered with a fresh partial snapshot; a
  request before the first scope with `no_scope`; type filters with
  `invalid_op`. `Doc.dump_scope(anchors)` returns the partial snapshot
  and stubs. Whole-document clients are unaffected. Verified by a
  randomized replica simulation (`tests/test_scope_fuzz.py`) and an
  adversarial protocol client: a range delete or move needs every node
  of the range held, a neighbor must lie in the slot the request names,
  an id a deleted node still holds cannot be reused, rejection messages
  name no node outside the client's view, and `undo`/`redo` are refused
  for a scoped client on a session with global undo.

- Benchmarks and tests for the cost of partial replication
  (`benchmarks/bench.py`: `scope_join`, `project`, `project_view`,
  `scope_change`; `tests/test_scope_perf.py`): a scoped join of a
  259-node working set takes under a millisecond whether the document
  holds 1,000 or 50,000 nodes (a whole-document join of 50,000 takes
  140 ms), a projected commit and a scope change cost the same at any
  document size, a projected commit costs the same at any view size,
  and scope churn across a large document reaches a steady state.

### Changed

- A move whose named neighbor has since moved to another slot is
  rejected (and resynced) rather than following the neighbor there. A
  malformed request is logged as such, not as a server failure.

## [0.5.3] - 2026-09-08

### Added

- `Session.snapshot()` (the document as a client receives it) and
  `await Session.settled()` (every commit so far sent to every client),
  so a client can be checked against the server without a side channel.

## [0.5.2] - 2026-09-08

### Fixed

- **A rolled-back delete lost the node's remaining fields** (regression
  in 0.5.1): the rollback iterated the transaction's own inverse patch
  while the same-value check pruned it, so only the first field was
  restored and the failure was swallowed. Observable as a node that lost
  its color after a delete the server refused for referential integrity.
  Rollback now applies a copy.

### Changed

- Documentation: `to_json()` emits a `Ref` as a document path (the
  Serialize section said the target's ID); the `global` undo policy only
  affects clients that send `undo` on the wire, so a desktop app with
  thick views gets one user-level undo from the host's `doc.undo_manager`;
  how a host process writes into a bound session and stops it.

## [0.5.1] - 2026-09-08

Fixes from a review of 0.5.0. No wire or schema changes.

### Fixed

- **A `create` with an unknown position, or `before`/`after` without a
  `target_id`, produced nothing at all** — no patch, no error — and a
  client waiting on its `ref` waited forever. It is now an `invalid_op`
  error.
- **A write of the value a field already held committed and was
  broadcast** (with a version bump). `apply_operations` now drops a
  write that leaves the field at the value the transaction started
  from, as attribute assignment already did, so such an `op` is answered
  with the documented empty patch carrying the stored value.
- **`id` was not a guarded name on `@node` classes**: a method or field
  called `id` (or any other AtomNode attribute) silently overrode the
  node API. Members and fields are both checked now.
- `WebSocketTransport` is exported from `atomdoc`.
- **`Doc.restore(wire)` without `root_type=`** built a stand-in root
  class whose fields were unreachable, failing far from the call. It now
  resolves the root class from `nodes=` or raises a `TypeError`.
- **An `undo`/`redo` whose step applied nothing** (its targets were
  gone), or with nothing left to revert, got no reply. Every request
  that carries a `ref` is now answered: such a request gets an empty
  `patch` at the current version.
- **Malformed `op` frames** (an unknown operation code, a field the
  node's type does not have) were answered as `rejected` with a resync;
  they are `invalid_op` errors now, with nothing applied and no
  snapshot.
- **`allowed_types` omitted subclasses** a slot accepts by isinstance
  (`Array[Shape]` also holds a registered `Circle`); every accepted type
  is listed now. `allowed_type` stays the one declared type.
- An `op` that names the root by its ID is compared as the root spelled
  `0` when deciding whether its echo is verbatim (`source_client`).

### Changed

- Documentation: an undo step whose targets are gone is skipped and
  consumed (it was documented as rejected and kept, which is true only
  of a step that fails validation or referential integrity); the
  steps of a multi-step undo before a failing one stand and are
  broadcast. `source_client` is `null` for a commit that differs from
  the request in any way, not only when a normalizer ran.

## [0.5.0] - 2026-09-08

Confirmed structure. The thick client (atomdoc-ts 0.5.0) no longer
applies structural edits before the server confirms them, and the
session no longer corrects a client's slot order after moves. Wire
format unchanged.

### Changed

- **A request that commits nothing is answered with an empty patch.**
  The session used to answer a no-op `op` (and follow every move) with
  the full order of the slots it touched as a chain of moves, so an
  optimistic client could correct its frame. The answer is now a
  `patch` at the current version carrying the request's `ref`, no
  ordered operations, and the stored values of the fields the request
  wrote. Moves that commit are echoed once, like any change.

## [0.4.7] - 2026-09-07

Validator ergonomics. No wire or schema changes; atomdoc-ts 0.4.7 is
the same code as 0.4.6, re-tagged to keep the versions in step.

### Fixed

- **A validator on a derived `@node` class could not use the class's
  `ClassVar` members or helper methods**: they were carried onto the
  node type but not onto the validator model built for the class. The
  model now gets the same members.

### Added

- `validation_causes(exc)`: the original exceptions a validator raised,
  recovered from a Pydantic `ValidationError`, so an application can
  re-raise its own exception type with the original as the cause.

## [0.4.6] - 2026-09-07

`@node` keeps the source class's behavior. No wire or schema changes;
atomdoc-ts 0.4.6 is the same code as 0.4.5, re-tagged to keep the
versions in step.

### Fixed

- **`@node` silently dropped the source class's methods, properties,
  classmethods, staticmethods and class constants.** They are now
  carried onto the node type (property setters write through to
  fields); a name that would shadow the node API raises a `TypeError`
  instead of overriding it silently.

## [0.4.5] - 2026-09-07

Validators on derived node classes, union and bare `Array` slots. The
schema export gains `allowed_types` per slot (additive; older clients
ignore it).

### Fixed

- **A `@model_validator` or `@field_validator` declared on a derived
  `@node` class never ran.** The derived class stops being a `BaseModel`
  once its base is the node class, so no validator model was built for
  it and it silently used the base's. A model is now built from the
  base's model plus the derived class's own fields and validators; the
  inherited rules still run.
- **`Array[A | B]` broke node-type discovery and the schema export.**
  Union slots are supported: both types are discovered, inserts of any
  other type are refused, and the export carries the accepted types.
- **A bare `Array` silently became a state field.** It is now a slot that
  accepts any node type.

### Added

- Schema export: each slot carries `allowed_types` (all accepted node
  types; empty for any node) alongside `allowed_type`, which is now
  `null` when there is not exactly one.

## [0.4.4] - 2026-09-07

Node inheritance and serialization fixes requested by the MRML-successor
client. Wire format and schema export shape unchanged; atomdoc-ts 0.4.4 is
the same code as 0.4.3, re-tagged to keep the versions in step.

### Fixed

- **`@node` classes could not inherit from each other.** A derived
  `@node` class was built directly on `AtomNode`, so it was not a
  subclass of its base, an `Array[Base]` slot refused it, it had to be
  registered by hand, and only subclassing `AtomNode` directly worked —
  losing the base's `@model_validator`. A `@node` class now derives from
  its base's node class (or the node class made from a base source
  class), inherits its fields, is discovered with it, and a derived
  Pydantic source keeps the base's validators.
- **Inherited fields lost their defaults, factories and `Field`
  constraints, and an inherited `Ref[T] | None` got a descriptor object
  as its default** (which then reached `json.dumps`). The base's
  processed declarations are recovered instead of its descriptors.
- **`dump()`, `to_json()` and patches did not serialize collections of
  frozen models** (`list[Color]`, `dict[str, Color]`); only a top-level
  model was dumped. Containers are now walked.

## [0.4.3] - 2026-09-07

First release from the monorepo; atomdoc-ts 0.4.3 is the same code as
0.4.2, re-tagged to keep the versions in step.

### Changed

- **`to_json()` emits references as document paths** (`"/transforms/2"`,
  `null` when unresolved) instead of raw node IDs, so the ID-free export
  is usable on its own. `dump()` is unchanged.

### Added

- `ChildrenView.remove(*nodes)`: delete children by node. Its docstring,
  and the error raised when appending a node already in the document,
  point at `node.move(...)` for reparenting and reordering.

## [0.4.2] - 2026-09-07

Fixes from a fourth adversarial review and an end-to-end integration
pass. Adds a performance suite. Wire format unchanged; a thick client
now receives slot-order corrections after moves (atomdoc-ts >= 0.4.2
applies them; older clients apply them as ordinary patches).

### Fixed

- **Concurrent moves could leave a thick client's slot order wrong for
  good.** A remote move anchored at a node the client had a pending move
  for is vacuous in the client's frame while real on the server, and a
  move the server found already satisfied produced no patch at all. The
  session now follows the echo of every `op` containing a move, and
  answers every `op` that commits nothing, with a patch to the requester
  alone at the current version giving the full order of each slot it
  moved into (and, for a no-op, the values it holds).
- **The request context leaked across the awaits of an error reply**, so
  a host-side commit landing meanwhile was labeled with the failed
  request's `ref`, credited to that client's undo history, and left
  queued until some later request flushed it. The context now lives only
  for the synchronous dispatch.
- **A connecting client could receive versions out of order**: its
  buffered patches were drained without the flush lock. Promotion and
  drain now hold it.
- **An empty state entry (`{"id": {}}`) committed a version** and an
  undo step. It is ignored.
- **A listener failure truncated a multi-step undo and a multi-entry
  journal.** Both now finish and report the failures together.
- **A `KeyboardInterrupt` in a change listener wedged the document** in
  the change stage. The commit is closed before it propagates.
- **The WebSocket transport dropped the connection on a malformed
  frame** without a word, and swallowed session errors. It replies
  `invalid_op` and keeps the connection; session errors are logged.
- **A dead client kept its per-client undo manager** subscribed to the
  document; `unbind()` left scheduled flushes running.
- **`children[i]` could return the wrong node after an insert, delete or
  move** (a regression of the index cursor below): the cursor is now
  tied to a document-wide tree version and discarded on any structural
  change. **Per-node default copies shared nested model instances** (a
  regression of the structural copy below): models inside container
  defaults are deep-copied again.
- **An undo manager with an `accept` filter dropped the redo entry for
  its own undo** when the filter declined that commit.

- **A tree about a thousand levels deep crashed with `RecursionError`**
  on `dump()`, `restore()`, `descendants()`, `adopt()`, and deleting the
  chain. Every tree walk is now iterative. (Serializing such a dump with
  the standard `json` module still hits the interpreter's recursion
  limit; that is json's limit, not the document's.)
- **`children[i]` in a loop was quadratic.** Children are a linked list,
  so each index walked from the start. The slot view is now cached per
  node and keeps a cursor, so a sequential scan costs O(1) per step.
  `len()` still walks the list; iterate instead of indexing.
- **Per-node default copies used `copy.deepcopy`**, a quarter of the cost
  of creating a node with a 4x4 matrix default. Defaults are now copied
  structurally.

### Added

- **Performance suite.** `benchmarks/bench.py` sweeps Slicer-like scenes
  across sizes and reports per-item cost and the scaling ratio;
  `--profile <scenario>` prints a cProfile. `tests/test_scaling.py` runs
  in the normal suite and fails if any of sixteen operations turns
  quadratic, plus a 5000-deep chain round trip.

## [0.4.1] - 2026-09-07

Fixes from an outside review of the synchronization layer. No wire
format changes; works with atomdoc-ts >= 0.4.1 (whose thick client
relies on every patch carrying the request `ref`).

### Changed

- **Change listeners are post-commit observers.** A listener that raises
  no longer rolls the commit back; failures surface afterwards as
  `ListenerError`. See the first Fixed entry.

### Fixed

- **A failing change listener rolled back a commit that other listeners
  had already acted on.** A session had already queued the broadcast, so
  other clients received a change the server then reverted; the undo
  manager kept an entry for it; and events exposed live internal buffers
  that the rollback rewrote. Change listeners are now post-commit
  observers: every listener runs, the commit stands, events are copies,
  and the failures are raised afterwards as `ListenerError` (with
  `errors` and `__cause__`). Validation that should veto a commit belongs
  in model validators or normalizers, which run before.
- **A broadcast patch carried the client's raw values, not the validated
  ones.** Sending `"7"` to an `int` field stored `7` and broadcast
  `"7"`. Forward patches now serialize the value as stored. Such a commit
  is not the sender's verbatim echo, so it goes out with `source_client:
  null` and the sender applies it too.

## [0.4.0] - 2026-09-06

Ports the DocNode v0.4 lifecycle and undo improvements from
[DocuKit](https://github.com/docukit/docukit), and adds references between
nodes. The operations wire format is unchanged; the schema export gains a
`refs` block, the `"ref"` tier, and `Field(...)` constraints (see Added).

### Fixed
- **`Field(...)` on a plain `@node` class was ignored.** The `FieldInfo`
  object leaked through as the field's default value, and its constraints
  (`ge`, `le`, ...) were never enforced. The default is now unwrapped and
  the constraints are checked at commit, as they already were for a
  `BaseModel` source.
- **Schema export dropped `Field` constraints.** `opacity: float =
  Field(ge=0.0, le=1.0)` exported as `{"type": "number"}` for both plain
  and `BaseModel` nodes. Bounds and other `Annotated` metadata now appear
  in `json_schema`, and each property carries its `default`.
- **Rollback applied inverse operations in the wrong order.** A
  transaction body that raised after inserting a node and moving an
  existing node into it deleted the existing node for good. `abort()` now
  rolls back in reverse and always returns the document to idle, even if
  an inverse operation fails.
- **Rolling back a write to a required `Ref[T]` wedged the document.** An
  unset required field serializes as `null`, which the reference adapter
  refused on the way back. `null` now round-trips as "unset" for every
  field type, and an unset required field reads as `None` rather than an
  internal sentinel.
- **`Field(default_factory=...)` ran once per class**, so every node shared
  one mutable default and mutating it corrupted the class default and the
  schema export. Factories now run per node, mutable literal defaults are
  copied per node, and `default_factory` / `default=None` on a `BaseModel`
  source are no longer dropped.
- **`Field(alias=...)` with a constraint disabled commit validation.**
- **Non-JSON defaults (`datetime`, `Decimal`, `Enum`, `set`) broke the
  schema export**, which broke the WebSocket handshake.
- **A handle to a node that was deleted and then restored (undo,
  rollback) went stale.** The restore created a new object under the same
  ID; the old handle still passed the "is attached" check, so writes
  through it were broadcast but never applied, and a delete through it
  corrupted the tree. A restore now revives the original object, so
  handles survive undo and rollback; attachment is checked by identity,
  and a stale object is refused.
- **A failing nested transaction aborted the enclosing one and left the
  document idle**, so the rest of the outer block auto-committed
  statement by statement. A nested failure now propagates and only the
  outermost transaction rolls back, as a whole. `apply_operations`
  inside an open transaction therefore raises instead of skipping.
- **The root node never got per-node defaults**, so a mutable class
  default (`tags: list[str] = []`) was shared by every document in the
  process and mutations to it were not saved.
- **`null` in a state patch skipped type validation** for a field whose
  default is not `None`, even in strict mode.
- **Unknown state keys, unknown operation codes, and nodes of the wrong
  type for a slot were accepted** from operations and from the local
  API. All three now raise; `Array[T]` is enforced on insert and move.
- **Handles nested in a composite frozen value (a handle inside a
  material) were invisible** to `doc.handles()` and the schema export.
- **Two node classes sharing a `node_type` were silently merged** when
  discovered through slots; this now raises like the explicit `nodes=`
  path does.
- **Session: `create`, `undo` and `redo` patches were labeled as the
  requester's echo** although the requester never applied those
  operations locally, so a thick client dropped them. Only an `op` whose
  operations the commit carries verbatim is an echo; every patch
  produced by a request now carries the request's `ref`.
- **Session: a client connecting during a commit could receive the same
  change in its snapshot and as a patch**, or miss it. The handshake
  now takes the snapshot atomically and holds newer patches until the
  snapshot is sent; a failed handshake leaves nothing registered.
- **Session: commits made outside a request (the host editing
  `session.doc`) were not broadcast** until the next client message, and
  a resync snapshot ignored them. They are now flushed as they happen;
  pending broadcasts go out before a resync snapshot.
- **Session: a malformed frame could leave the request context set**,
  labeling later host-side commits as that client's echo.
- **The same node twice in one insert linked it to itself**, hanging every
  later traversal. Rejected now, as is a duplicate ID within an adopted
  fragment or a dump. Adopting the same fragment twice in one call yields
  two distinct copies, and `adopt()` reseeds the ID session.
- **Moving a node into a detached parent** orphaned it while it stayed in
  the node map and the reference index. Rejected now.
- **`Doc(snapshot)` never checked references**, so dangling ones could be
  born at construction. Checked now, like restore.
- **`UndoManager.undo()` dropped a step it could not apply** (for example
  one that would delete a node a peer has since referenced). The step is
  kept and the error propagates.
- **`doc.handles()` missed handles inside lists and dicts**, and a union
  of handle types exported the first one's strength rather than the
  strongest.
- **Same-named value types from different modules** silently overwrote
  each other in the export. Now an error.
- **Exported schemas leaked `$defs` for recursive value types** and a
  stranded `discriminator.mapping`.
- **Session: a well-formed `op` that failed was dropped in silence.**
  `apply_operations` swallowed the failure inside the transaction the
  session wrapped around it, so no `rejected` error, no snapshot, and no
  patch went out. The session now applies strictly: a missing target is a
  failure, and any failure is a rejection with a resync snapshot.
- **Session: a multi-step undo broadcast only the last patch**, and a
  change committed outside any request was either dropped or sent to a
  client that had connected after it (and already had it in its snapshot).
  Every commit is broadcast, to the clients connected when it happened.
- **Session: a normalizer's additions were invisible to the sender.** A
  patch that carries more than the client sent is no longer labeled as
  that client's echo.
- **Session: a non-object frame dropped the connection** instead of
  returning `invalid_op`.
- **Node ID sessions carry 5 random characters instead of 3.** Two
  sessions minted in the same millisecond now collide with probability
  1 in ~1.07 billion rather than 1 in 262,144. IDs grow by two
  characters; old and new widths coexist, IDs are opaque strings.
  This diverges from DocuKit's generator, which is intentional.
- **`Doc.restore` could mint a colliding ID session.** The session was
  minted before the nodes were loaded; if it matched a session already in
  the dump, new nodes would silently overwrite existing ones. Restore now
  checks the loaded IDs and re-mints on collision.

- **Move replay lost position.** Applying a move operation (from undo/redo
  or a remote peer) ignored the recorded `prev`/`next` siblings and always
  appended to the target slot. Moves now land where they were recorded.
- **Undo stack eviction was inverted.** A full undo stack discarded the new
  entry instead of the oldest one.
- **`on_normalize` was unreachable.** `Extension` had no registration hook,
  so nothing user-written could run during the `init` stage.
- Mutating the document during the `init` stage raised; extension
  registration may now mutate the document.
- **Normalizer changes bypassed validation.** Pydantic validation ran before
  normalizers, so nodes a normalizer inserted or edited were never checked.
  Validation now runs after normalization, before the change event.


### Added

- **Session undo policy.** `Session(doc, undo=...)` chooses what a
  client's `undo`/`redo` means: `"per-client"` (default) keeps a history
  per connected client and reverts only that client's own commits, which
  is what a thick client does locally; `"global"` is the previous
  behavior (any client reverts the document's last commit, whoever made
  it), right for one user with several views; `"none"` refuses the
  requests with error code `unsupported`. A per-client step that no
  longer applies is answered with `rejected` (no snapshot) and kept for
  a retry. `UndoManager` gained an `accept` filter to support this.
- **References.** `Ref[T]` (one target), `list[Ref[T]]` (many), either
  `| None`. Reading resolves to the node; assigning accepts a node or an
  ID; the stored value is the target's ID. The document keeps a reverse
  index (`doc.referrers(node, field=...)`, never serialized, rebuilt on
  restore) and checks referential integrity at commit: references must
  resolve to a node of the declared type, and a node that is still
  referenced cannot be deleted (policy `restrict`). Violations raise
  `RefIntegrityError` and roll the transaction back. `node.ref_id(name)`
  returns the unresolved ID. A dump with dangling references fails to
  restore in strict mode and warns otherwise.
- **Schema export:** field tier `"ref"` and a per-node-type `refs` block
  (`target_type`, `many`, `policy`).
- **Handles.** `Handle` (frozen: `uri`, `media_type`, `digest`) with a
  class-level `strength` of `"weak"` (default) or `"strong"`.
  `doc.handles(strength=...)` lists what the document depends on without
  resolving anything. Exported per field (`handles`) and per value type.
- **Tagged unions of values.** A union of frozen models is now tier
  `atomic` (it was `mergeable`), its members are discovered as value
  types, and it exports as an inlined `anyOf`/`oneOf` with any Pydantic
  discriminator. `JsonValue` is re-exported for open-ended values.
- **Composition.** `dump(node)` serializes a subtree; `doc.adopt(fragment,
  parent, slot, position, target)` inserts it keeping its IDs and internal
  references, re-minting only IDs that collide with the receiving document.
- **Rejected requests resync the sender.** When a well-formed `op` or
  `create` fails against the current document, the session replies with
  `error` code `rejected` and then a fresh `snapshot` for that client only,
  instead of `invalid_op` and silence. Malformed requests still get
  `invalid_op`.
- Exported JSON schemas are self-contained: local `$defs` are inlined
  (a recursive definition becomes `{}`).
- `apply_operations(..., strict=..., raise_on_error=...)`: `strict` makes a
  missing target a failure (what a server wants); `raise_on_error`
  propagates a failure after the rollback instead of skipping the entry.
- `apply_operations(..., strict=..., raise_on_error=...)`: `strict` makes a
  missing target a failure (what a server wants); `raise_on_error`
  propagates a failure after the rollback instead of skipping the entry.
- `mint_session_id(created_at_ms, existing)`, `session_prefix(node_id)`,
  and `node_id_factory(..., existing_sessions=...)` in `atomdoc._id`.
- **Doc-owned undo manager.** Every `Doc` has `doc.undo_manager`, configured
  with `Doc(undo_manager=UndoManagerConfig(max_steps=..., merge_interval=...))`.
  It is disabled by default (`max_steps=0`). The standalone
  `UndoManager(doc)` constructor still works and still defaults to 100 steps.
- **Merge interval.** Transactions committed within `merge_interval` seconds
  of each other collapse into a single undo step. Off by default.
- **Transaction flags.** `ChangeEvent.flags` carries `TransactionFlags`.
  `doc.transaction(skip_undo=True)` and
  `doc.apply_operations(ops, skip_undo=True)` mark transactions the undo
  manager ignores — use them when applying operations from a remote peer.
- **Undo history transfer.** `undo_manager.export_history()` /
  `import_history()` move undo and redo state between matching documents
  (same ID and root type), for example when a document is rebuilt from a
  newer snapshot.
- **Normalizers run on construction** (and after `Doc.restore`), so
  extensions can establish invariants such as a default child. Nothing done
  during initialization enters undo history.
- **`Extension(register=...)`** receives the `Doc` during the `init` stage and
  may call `doc.on_normalize`, `doc.on_change`, and mutate the document.
- **Pluggable node IDs.** `Doc(node_id_generator=NodeIdGenerator(generate,
  validate, extract_time=None))`. Without `extract_time`, `generate` is used
  for every node and all IDs are validated on `Doc.restore`; with it, child
  nodes keep the compact Lamport-style IDs. `default_node_id_generator()`
  returns the lowercase-ULID default.
- `NodeRange.move` / `AtomNode.move` accept `position="before"` / `"after"`
  with a sibling as the target.
- `merge_operations(*ops)` concatenates operation sets.
- `UndoManager.clear()`, `UndoManager.dispose()`, `is_enabled`, `max_steps`,
  `merge_interval`.
- `Session` uses `doc.undo_manager` when it is enabled, otherwise it creates
  a standalone 100-step manager as before.

### Changed

- `Doc.restore` runs normalizers after the tree is loaded rather than on the
  empty document.
- `AtomNode.move(target, slot_name, position)`: `slot_name` is now optional
  and only required for `append`/`prepend`.

## [0.3.0] - 2026-04-20

### Changed

- **Breaking wire protocol change**: state values in `op` and `patch` messages
  are now **native JSON** (strings, numbers, booleans, arrays, objects, null)
  rather than JSON-stringified strings. This aligns `op`/`patch` with `snapshot`
  and `create` messages, which already used native JSON. Opaque/bytes fields
  continue to travel as base64-encoded JSON strings; receivers decode based on
  the field's schema tier.
- `StatePatch` type alias is now `dict[str, dict[str, Any]]`.
- Renamed `AtomNode._stringify_state_key` → `AtomNode._state_key_to_json`.
  `_state_to_json` and `_parse_state_key` now delegate to the existing
  `_state_to_json_plain` / `_parse_json_value` helpers.

### Migration

Clients speaking the old protocol will not interoperate with this release. Bump
both server and client together. If you hand-build `state` patches in tests or
tooling, drop the outer `json.dumps(...)` call.

## [0.2.0] - 2026-03-30

### Added

- **Server protocol layer**: `Session` class manages a `Doc` and its connected
  clients, handling schema delivery, snapshots, patches, and operation routing.
- **Abstract transport**: `Transport` and `ClientConnection` abstract base
  classes for pluggable communication channels.
- **WebSocket transport**: `WebSocketTransport` built on the `websockets`
  library (install with `pip install atomdoc[server]`).
- **Wire protocol**: message types for server-to-client (`schema`, `snapshot`,
  `patch`, `error`) and client-to-server (`op`, `create`, `undo`, `redo`).
- **Schema export**: `Doc.atomdoc_schema()` produces JSON Schema with
  `x-atomdoc` extensions describing field tiers, slots, and frozen value types
  for language-agnostic clients.
- **Operation serialization**: `operations_to_wire()` and
  `operations_from_wire()` for converting operations to/from JSON.

## [0.1.0] - 2026-03-15

### Added

- **Core document model**: `Doc` class with tree-structured nodes, automatic
  node type discovery, and clean JSON / wire-format serialization.
- **`@node` decorator**: converts plain classes or Pydantic `BaseModel`
  subclasses into document node types with optional custom type names.
- **`Array[T]` slots**: ordered child collections with `append`, `prepend`,
  `insert`, `delete`, `clear`, indexing, slicing, and iteration.
- **Frozen value types**: Pydantic `frozen=True` models as atomic fields,
  replaced as a unit with last-write-wins semantics.
- **Transactions**: context-manager API for batching multiple mutations into a
  single change event, with automatic rollback on exceptions.
- **Undo/redo**: `UndoManager` with full forward and inverse operation tracking.
- **Change events**: `on_change` callback fires once per transaction with
  `Diff` (inserted, deleted, updated nodes) and `Operations`.
- **Validation**: full Pydantic validation at transaction commit time, including
  field constraints, field validators, and cross-field model validators.
- **Tree navigation**: `parent`, `next_sibling`, `prev_sibling`, `ancestors`,
  `descendants` via the `Doc` instance.
- **Field tiers**: automatic tier inference from type annotations (mergeable,
  atomic, opaque, structure).
- **Extensions**: bundle node types and normalization hooks with idempotency
  checking.
- **285 tests** covering the full API surface.
