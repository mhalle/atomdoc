# AtomDoc

> **This is a conceptual prototype for a synchronized document system
> based on Pydantic models. It is both conceptually and directly based on
> [DocuKit](https://github.com/docukit/docukit). This project is fully
> unsupported and intended for exploration only.**

AtomDoc explores local-first document models for Python with type-safe
schemas, semantic atomicity, and operation tracking.

The companion TypeScript client package lives beside this one, in
[`../typescript`](../typescript/README.md); the wire protocol both speak
is [`../PROTOCOL.md`](../PROTOCOL.md).

## What makes this distinct

An AtomDoc schema **dictates the shape of a document** — its node types,
their fields, their allowed children, and their default values. Pydantic
is used throughout: to define the schema, to serialize and deserialize
documents, and to validate state at transaction boundaries.

The key idea is **semantic atomicity**: Pydantic `frozen=True` models
define the boundary of mutation. A frozen model like `Color` must be
replaced as a whole — there is no operation that changes just the red
channel. This prevents invalid transient states: a user cannot produce a
malformed color by editing one component at a time or by typing half a
hex string. The operation layer enforces that the smallest unit of change
for a `Color` is the entire `Color`. (An editing UI must enforce the
same boundary — presenting color edits as a single atomic action, not
as three independent field edits.)

This means the schema does double duty: it describes the data **and** it
describes the granularity of change. Primitive fields (`str`, `int`,
`float`, `bool`) are independently editable — concurrent edits to
different fields merge cleanly. Frozen model fields are atomic — they
are replaced as a unit, with last-write-wins on conflict. The merge
semantics are derived from the type annotations, not configured
separately.

## Features

- **Core document model**: `@node` decorator, `Array[T]` slots, frozen value types (Pydantic), transactions, built-in undo/redo with merge interval and history transfer
- **Server protocol layer**: `Session`, `Transport` (abstract), `WebSocketTransport`
- **Wire protocol**: schema/snapshot/patch messages (server to client), op/create/undo/redo (client to server)
- **Schema export**: `atomdoc_schema()` — every node and value type with its JSON Schema, field tiers, defaults, slots, references, and handles
- **References**: `Ref[T]` fields point at other nodes in the same document, with a reverse index and referential integrity checked at commit
- **Validation**: full Pydantic validation at transaction commit time
- **Extensions**: bundle node types and normalization hooks
- **Full test suite** (`uv run pytest`)

## Requirements

Python 3.12+ and Pydantic 2.

AtomDoc is not on PyPI; install it from GitHub:

```bash
pip install "atomdoc @ git+https://github.com/mhalle/atomdoc#subdirectory=python"
```

For the server protocol layer, install with the `server` extra:

```bash
pip install "atomdoc[server] @ git+https://github.com/mhalle/atomdoc#subdirectory=python"
```

To pin a release, put its tag before the `#`: `.../atomdoc@v0.8.1#subdirectory=python`.

## Quick start

### Define your schema

```python
from pydantic import BaseModel
from atomdoc import node, Array, Doc

# Atomic value type — frozen, replaced as a unit
class Color(BaseModel, frozen=True):
    r: int = 0
    g: int = 0
    b: int = 0

# Node types — @node turns a class into a document node. A plain class
# like this one skips validation; derive from BaseModel to validate
# (see "Plain classes skip validation").
@node
class Annotation:
    label: str = ""
    color: Color = Color()

@node
class Page:
    title: str = ""
    annotations: Array[Annotation] = []
```

`Array[T]` declares an ordered collection of child nodes. Everything
else is a state field.

### Create a document

```python
doc = Doc(Page(
    title="Hello",
    annotations=[
        Annotation(label="Important", color=Color(r=255)),
        Annotation(label="Draft"),
    ],
))
```

Node types are auto-discovered from the schema — no registration needed.

### Read like plain Python

```python
doc.root.title                          # "Hello" — just a str
type(doc.root.title)                    # <class 'str'>
len(doc.root.annotations)              # 2
doc.root.annotations[0].label          # "Important"
doc.root.annotations[0].color.r        # 255
isinstance(doc.root.annotations[0], Annotation)  # True

for ann in doc.root.annotations:
    print(ann.label, ann.color)
```

Arrays support indexing, slicing, iteration, `len`, `bool`, and `in`.

### Mutate

After creation, mutations happen inside transactions:

```python
with doc.transaction():
    doc.root.title = "Updated"
    new_ann = doc.create_node(Annotation, label="New")   # a node with an ID, not yet in the tree
    doc.root.annotations.append(new_ann)            # add to end
    doc.root.annotations.prepend(another)           # add to start
    doc.root.annotations.insert(2, mid)             # insert at index (clamped to the ends)
    doc.root.annotations[0].delete()                # remove node
    doc.root.annotations.remove(ann)                # same, by node
    doc.root.annotations.clear()                    # remove all
```

`doc.create_node(Type, **fields)` makes a node of a registered type with
the given field values (defaults fill the rest); it joins the document
when appended, prepended, inserted, or adopted. A child array such as
`doc.root.annotations` is a `ChildrenView`: indexable, iterable, sized,
with the mutators above.

Removal is deletion: a node cannot be detached and kept. To put a node
somewhere else, move it, which is one operation and does not trip
reference integrity. Appending a node that is already in the document
raises; nodes are moved within or across child arrays with `move`. Append
or prepend to a slot on a new parent, or position next to a sibling:

```python
with doc.transaction():
    ann.move(other_page, "annotations")                 # append to a slot
    ann.move(other_page, "annotations", "prepend")
    ann.move(sibling, position="after")                 # next to a sibling
    first.to(last).move(sibling, position="before")     # a contiguous range
```

### References

`Array[T]` is **ownership**: every node has exactly one owner and one
position in the tree. `Ref[T]` is **association**: a field that points at
another node in the same document without controlling its lifetime.

```python
from atomdoc import Ref

@node
class Transform:
    name: str = ""
    parent: Ref["Transform"] | None = None      # self-reference

@node
class Volume:
    transform: Ref[Transform] | None = None     # one target, optional
    sources: list[Ref["Volume"]] = []           # many targets

@node
class Scene:
    transforms: Array[Transform] = []
    volumes: Array[Volume] = []
```

Reading a reference resolves it to the node; assigning accepts a node or
its ID. On the wire and in `dump()` the value is the target's node ID; in
`to_json()`, which carries no IDs, it is the target's document path as a
bare JSON Pointer (RFC 6901) relative to the export root
(`"/transforms/2"`), or `null` if it does not resolve. The pointer
resolves against the exported document with any JSON Pointer library. It
is not self-describing: a reader without the schema sees a plain string.
If that matters to consumers, a future option could select the syntax,
for example a JSON Reference object (`{"$ref": "#/transforms/2"}`) that
marks references on sight at the cost of a different value shape.

```python
with doc.transaction():
    vol.transform = t2                  # or t2.id
vol.transform is t2                     # True
vol.ref_id("transform")                 # "-4_D.0" — the stored ID
doc.referrers(t2)                       # [vol]
doc.referrers(t2, field="transform")    # only via that field
```

The document keeps a reverse index and checks **referential integrity at
transaction commit**, where whole-document invariants belong:

- every reference must resolve to a node of the declared type, and
- a node that is still referenced cannot be deleted (delete policy
  `restrict`).

A violation raises `RefIntegrityError` and rolls the transaction back.
Because the check runs at commit, re-pointing referrers and deleting the
old target in one transaction is fine. Moving a node is not a delete, so
reparenting never trips the check. Undo restores deleted nodes with their
original IDs, so references survive undo and redo.

The index is derived state: it is never serialized, and `Doc.restore`
rebuilds it. A dump whose references do not resolve fails to restore
with `strict_mode=True` (the default, on `Doc(...)` and `Doc.restore`)
and warns otherwise, leaving the field reading as `None`.

References never cross documents. To point at something outside the
document — another document's node, a file, an ontology term — use a
[handle](#handles). Choosing `Ref` over a handle asserts that the two
nodes ship together.

### Handles

A `Handle` is a frozen value naming something outside the document. It
is an ordinary atomic field, so undo and sync move only the handle, never
the data behind it. Each handle type declares its **strength**: whether
the document is usable without resolving it.

```python
from atomdoc import Handle

class VoxelData(Handle):          # the document is useless without it
    strength = "strong"

class Terminology(Handle):        # nice to have; weak is the default
    pass

@node
class Volume:
    data: VoxelData | None = None
    term: Terminology | None = None

with doc.transaction():
    vol.data = VoxelData(uri="s3://bucket/vol.nii.gz", digest="sha256:...")

doc.handles(strength="strong")    # [(vol, "data", VoxelData(...))]: the hard
                                  # dependency list, without resolving anything
```

`Handle` has `uri` (required) and `media_type` and `digest`, which
default to `""` and are always present in dumps and patches; subclasses
may add fields. Declare `strength` as a plain class attribute, not an
annotated field. Strength is exported per field (`handles` in the schema), so a
service can answer "can I open this?" from the schema and a dump alone.

### Heterogeneous values

Two tools cover values whose type varies:

- **A closed set:** a union of frozen models. It is one atomic value on
  the wire, and with a Pydantic discriminator it exports as a tagged
  `oneOf`.

  ```python
  class Scalar(BaseModel, frozen=True):
      kind: Literal["scalar"] = "scalar"
      v: float = 0.0

  class Vec3(BaseModel, frozen=True):
      kind: Literal["vec3"] = "vec3"
      v: tuple[float, float, float] = (0.0, 0.0, 0.0)

  @node
  class Override:
      target: Ref[Volume] | None = None
      field: str = ""
      value: Annotated[Scalar | Vec3, Field(discriminator="kind")] = Scalar()
  ```

- **An open set:** `JsonValue` (re-exported from Pydantic). Any JSON value,
  stored natively, mergeable, exported as an unconstrained property. The
  schema cannot say more, so validate it yourself where the rule lives —
  for a `(target, field, value)` override, a normalizer that looks up the
  target's field adapter and validates `value` against it.

### Composition

A document is the smallest unit whose references all resolve, and so the
smallest unit that ships. Documents compose by **adoption**: a subtree
dumped from one document is inserted into another, keeping its IDs.

```python
fragment = scene_doc.dump(scene_doc.root)           # or any node; a subtree dump feeds adopt, not restore
with library.transaction():
    [scene] = library.adopt(fragment, library.root, "scenes")
```

`adopt(fragments, parent, slot, position="append", target=None)` takes
one dump or a list of them, inserts them into `slot` of `parent` (which
must accept the fragment's node type), at the end, at the start, or
`"before"`/`"after"` a `target` sibling, and returns the new nodes.

Nothing inside the fragment is rewritten — references between its nodes
stay intact and outside citations of its node IDs remain valid. The only
exception is an ID that already exists in the receiving document, which
is re-minted (and references to it inside the fragment follow). A
reference from the fragment to a node it does not contain must resolve
in the receiving document; the commit-time check enforces that. Adoption
emits ordinary insert operations, so connected clients reproduce it.

Decomposition is not symmetric: pulling a member back out means deciding,
per reference that crosses the boundary, whether it becomes a handle.
Reparenting alone keeps members extractable; promoting handles to
references afterwards is what welds them together.

When two adopted fragments each carry a node for the same external thing
(the same terminology code, the same coordinate frame), both nodes stay.
Sameness is then a handle comparison, not a reference comparison — which
is why such nodes should hold a handle in the first place.

### Multiple child arrays

A node can have multiple independently managed child collections:

```python
@node
class Note:
    text: str = ""

@node
class Slide:
    title: str = ""
    annotations: Array[Annotation] = []
    notes: Array[Note] = []

doc = Doc(Slide(
    annotations=[Annotation(label="x")],
    notes=[Note(text="y")],
))

len(doc.root.annotations)  # 1
len(doc.root.notes)        # 1
```

Each array is independent — its own ordering, its own operations.

### Nested nodes

Nodes can be nested arbitrarily:

```python
@node
class Section:
    heading: str = ""
    pages: Array[Page] = []

@node
class Document:
    title: str = ""
    sections: Array[Section] = []

doc = Doc(Document(
    title="My Doc",
    sections=[
        Section(
            heading="Chapter 1",
            pages=[
                Page(title="Intro", annotations=[Annotation(label="note")]),
                Page(title="Details"),
            ],
        ),
    ],
))

doc.root.sections[0].pages[0].annotations[0].label  # "note"
```

### Serialize

Two formats — clean JSON for reading, wire format for persistence. The
clean form nests children and omits node IDs; a `Ref` field is emitted
as the target's document path (a JSON Pointer such as `"/items/0"`,
`null` if unresolved). Use `dump()`, which keeps IDs and emits a `Ref`
as the target's ID, when the output must round-trip:

```python
# Clean JSON — no internal IDs, just data
doc.to_json()
# {"title": "Hello", "annotations": [{"label": "Important", "color": {"r": 255, "g": 0, "b": 0}}, {"label": "Draft"}]}

# Wire format — includes IDs, for dump/restore and operation replay
wire = doc.dump()
doc2 = Doc.restore(wire, root_type=Page)   # root_type= (or the class in nodes=) is required
```

### Undo / redo

Every document owns an undo manager. It is disabled by default; enable it
with `UndoManagerConfig`:

```python
from atomdoc import Doc, UndoManagerConfig

# UndoManagerConfig has two fields: max_steps (0 disables) and merge_interval (seconds)
doc = Doc(Page(title="Hello"), undo_manager=UndoManagerConfig(max_steps=100))

with doc.transaction():
    doc.root.title = "Changed"

doc.undo_manager.undo()
assert doc.root.title == "Hello"

doc.undo_manager.redo()
assert doc.root.title == "Changed"
```

`merge_interval` (seconds) collapses transactions committed in quick
succession into one undo step, so keystroke-level edits undo together:

```python
doc = Doc(Page(), undo_manager=UndoManagerConfig(max_steps=100, merge_interval=0.5))
```

Transactions can be excluded from undo history. Use this when applying
operations that came from a remote peer:

```python
doc.apply_operations(remote_ops, skip_undo=True)

with doc.transaction(skip_undo=True):
    ...
```

A `skip_undo` transaction is always isolated. If one is opened while
another transaction is in progress, the open transaction is committed
first, so your own pending edits keep their undo entry and only the
flagged work is excluded.

Undo history can be moved between two documents with the same ID and root
type, for example when a document is rebuilt from a newer snapshot:

```python
history = doc.undo_manager.export_history()
replacement = Doc.restore(snapshot, root_type=Page, undo_manager=UndoManagerConfig(max_steps=100))
replacement.undo_manager.import_history(history)
```

The exported history is plain JSON-serializable data. Its `last_update`
timestamp comes from the exporting manager's clock (wall-clock seconds by
default), so a merge window can continue across the transfer only when
both managers share a clock.

A standalone `UndoManager(doc)` can still be created; it defaults to 100
steps.

### Change events

```python
doc.on_change(lambda event: print(
    "inserted:", event.diff.inserted,   # set of node IDs
    "deleted:", event.diff.deleted,     # dict: node ID -> the removed node
    "moved:", event.diff.moved,         # set of node IDs
    "updated:", event.diff.updated,     # set of node IDs
))
```

Change events fire once per transaction, after all mutations,
normalization and validation are complete. Each event carries forward and
inverse operations for sync and undo, plus `event.flags`
(`TransactionFlags`), whose `skip_undo` tells listeners the transaction
was excluded from undo.

Listeners are observers of a commit that is already final. Every listener
runs whatever the others do, and a listener that raises cannot roll the
commit back: other listeners (a session broadcasting the change, a UI
store) have already acted on it. Their failures are collected and raised
to the caller afterwards as a `ListenerError`, whose `errors` holds each
exception and whose `__cause__` is the first. Validation that should veto
a commit belongs in model validators or normalizers, which run before.

### Transactions

Explicit transactions batch multiple changes into a single event:

```python
with doc.transaction():
    doc.root.title = "A"
    doc.root.annotations.append(ann1)
    ann2.delete()
# one change event fires here
```

Bare assignments auto-commit immediately:

```python
doc.root.title = "B"  # committed on its own
```

Exceptions roll back the entire transaction:

```python
with doc.transaction():
    doc.root.title = "Temporary"
    raise ValueError("oops")
# doc.root.title is unchanged
```

Transactions nest by joining: an inner `with doc.transaction()` (or any
mutation, or `apply_operations`) inside an open one becomes part of it.
There are no savepoints, so a failure inside the inner block propagates
and the outermost transaction rolls back as a whole. Every mutation
validates before it records anything, so an exception you catch inside
a transaction leaves it consistent.

Node handles stay valid across undo and rollback: a node deleted and then
restored is the same Python object.

## Storage

A `DocumentStore` keeps documents between runs. It holds bytes under a key,
so what you store is `doc.dump()` in whatever envelope you choose:

```python
import json
from atomdoc import ABSENT, Doc, DocumentNotFound, FileStore, StaleWrite

store = FileStore("documents")          # or SqliteStore("documents.db"), MemoryStore()

try:
    data, token = await store.read("lists/default")
    doc = Doc.restore(json.loads(data), root_type=TodoList)
except DocumentNotFound:
    doc = Doc(TodoList())
    token = await store.put("lists/default", json.dumps(doc.dump()).encode(), if_match=ABSENT)

with doc.transaction():
    doc.root.title = "Groceries"

# Only if nobody saved since we read; otherwise StaleWrite, and nothing is lost.
token = await store.put("lists/default", json.dumps(doc.dump()).encode(), if_match=token)
```

Each backend declares what it can promise in `store.capabilities`
(compare-and-set, expiry, durability, …), and asking for something it does
not claim raises `CapabilityError` rather than being ignored. `put(..., ttl=)`
and `touch(key, ttl)` give a document a renewable lease. Keys are
case-sensitive paths like `f"{owner}/{doc_id}"`; `store.list(prefix)` lists
them.

[`examples/local_storage.py`](examples/local_storage.py) is a runnable to-do
list built this way, with autosave, a conflict between two writers, and an
expiring scratch document (`uv run python examples/local_storage.py demo`).

## Server protocol

AtomDoc includes a server protocol layer for connecting clients to a
shared document over WebSocket (or any custom transport).

### Session and transport

```python
import asyncio
from atomdoc import Doc, Session, WebSocketTransport

doc = Doc(Page(title="Shared"))
session = Session(doc)

async def main():
    transport = WebSocketTransport(host="localhost", port=8765)
    await session.bind(transport)
    # Server is now accepting WebSocket connections
    await asyncio.Future()  # run forever

asyncio.run(main())
```

A client's `undo` and `redo` requests act on history the session keeps
for it, chosen by the `undo` policy:

```python
Session(doc)                    # "per-client": a client reverts only its own commits
Session(doc, undo="global")     # any client reverts the document's last commit
Session(doc, undo="none")       # undo/redo requests are refused
```

Per-client is the default because it is what a thick client does locally,
so both client kinds agree, and because it is safe with several users: a
step whose targets are gone (someone else deleted what it would revert)
applies as far as it can and is consumed, and a step that fails
validation or referential integrity is rejected and kept for a retry.
Global is right when one user looks at the document through several
*thin* views; under `global`, if `doc.undo_manager` is enabled the
session uses it, so host and clients share one history (`Session(doc,
undo_manager=...)` selects that `UndoManager` instance explicitly).
Otherwise the host's own `doc.undo_manager` is separate from the clients'
histories. `undo_steps=` sizes the per-client histories.

The policy only affects clients that send `undo`/`redo` on the wire.
Thick clients never do: each keeps its own local history, so two thick
views of one document have two undo stacks, and the policy is inert for
them. A desktop app that wants one user-level undo across thick views
gets it from the host: enable `doc.undo_manager` and call
`doc.undo_manager.undo()` there (it reverts the last commit whoever made
it, and the result reaches every view as an ordinary patch).

A host process writes into a bound session like any other code: mutate
inside `doc.transaction()` and the session broadcasts the commit (with
`ref: null`, `source_client: null`) as it happens. Host commits enter
`doc.undo_manager` unless made with `skip_undo`; they never enter a
client's per-client history. `session.snapshot()` is the document as a client receives it
(`doc.dump()` at `session.version`), for checking a client against the
server; `await session.settled()` waits until every commit so far has
been sent to every client. Stop a session with `await session.unbind()`
(which stops the transport it was bound to).

### Scoped clients (partial replication)

A client can hold part of the document. It connects with `?partial=1`,
receives the schema, and sends a `scope`: a set of anchors, each a node
id with an optional depth. The session answers with a partial snapshot
holding the subtrees under the anchors in full, with stubs (id and type,
no state) for their ancestors, the children past a depth bound, and the
targets of references the held nodes carry. From then on every commit
is projected onto what the client holds — state for its full nodes,
ordered operations with neighbors rewritten to the siblings it knows,
and visibility operations as nodes enter and leave its view — and a
later `scope` is answered with the delta between the old view and the
new, never a re-snapshot. A request that touches a node the client does
not hold in full is refused with `out_of_scope` and a fresh partial
snapshot. A scoped client's undo and redo act on its per-client history
here (they are refused under `undo="global"`). Nothing changes for
clients that connect without `?partial=1`.

```python
data, stubs = doc.dump_scope([{"id": section.id, "depth": 1}])
```

`Doc.dump_scope(anchors)` is the partial snapshot a client with those
anchors would receive, and the detached stubs as `[id, type]` pairs. A
custom transport marks a partial connection with
`ClientConnection.wants_partial`; the WebSocket transport reads
`partial=1` or `partial=true` from the connection URL's query.

Joining, a projected commit, and a scope change cost the size of the
view, not of the document (`benchmarks/bench.py`: `scope_join`,
`project`, `project_view`, `scope_change`). The wire protocol is
specified in [PROTOCOL.md](../PROTOCOL.md#partial-replication).

### Wire protocol

Messages from server to client:

| Message | Description |
|---------|-------------|
| `schema` | The document schema, as `atomdoc_schema()` exports it (sent on connect) |
| `snapshot` | Full document state (sent on connect); for a scoped client, its view, with `partial: true`, `stubs`, and `anchors` |
| `patch` | Incremental operations (broadcast after each change). `ref` is the `ref` of the client request that produced it (`null` for a host-side change). `source_client` is set only when the patch is the verbatim echo of that client's `op`; a `create`, `undo` or `redo` result, or an `op` the server recorded differently in any way (a normalizer, a coerced value, a different anchor), has `source_client: null`. Every request that carries a `ref` is answered: an `op` that changes nothing (a move to where the node already is, a write of the value held), or an undo with nothing left to revert, gets a `patch` to the requester alone at the current version with its `ref`, no ordered operations, and (for an `op`) the stored values of the fields it wrote. |
| `scope_ack` | The delta answering a `scope` from a client that already holds a view, shaped as a patch |
| `error` | Error response. `code` is `unknown_type` or `invalid_op` for a malformed request (missing fields, an unknown node type, operation code, field, or `create` position — nothing applied, no snapshot), `unsupported` for a request kind the session refuses (undo under `undo="none"`), or `rejected` when a well-formed request is invalid against the current document (a dangling reference, a validation failure, a node that is gone, an unknown `create` position, an undo step that fails validation or referential integrity — one whose targets are merely gone is skipped and consumed). A rejected request is rolled back and not broadcast; the sender of a rejected `op` or `create` then receives a fresh `snapshot` to replace its local copy (an undo step applied nothing on the client, so no snapshot follows; the steps of a multi-step undo before the failing one stand). For scoped clients also `out_of_scope` (a request touching a node not held in full; rolled back, then a partial snapshot) and `no_scope` (a request before the first `scope`). |

Messages from client to server:

| Message | Description |
|---------|-------------|
| `op` | Apply operations to the document |
| `create` | Create a new node and insert it into a slot |
| `undo` | Undo one or more steps of the requester's history (see the `undo` policy) |
| `redo` | Redo one or more steps |
| `scope` | Set the client's view: `anchors: [{id, depth?}]` (see [Scoped clients](#scoped-clients-partial-replication)) |

### Custom transports

Implement the `Transport` abstract class and `ClientConnection` to use
any communication channel (HTTP long-polling, WebRTC, etc.):

```python
from atomdoc import Transport, ClientConnection

class MyTransport(Transport):
    async def start(self, on_connect, on_message, on_disconnect):
        ...

    async def stop(self):
        ...
```

## Schema export

`Doc.atomdoc_schema()` describes the document to language-agnostic
clients without importing Python code: `root_type`, and for every node
type its `json_schema` (a JSON Schema for the node's fields),
`field_tiers`, `field_defaults`, `slots` (`allowed_type`, the one
declared type or `null`; `allowed_types`, every type the slot accepts,
registered subclasses included), `refs`, and `handles`; and every value
type's `json_schema`, `frozen`, and `handle`. Inheritance is not
exported: a subclass appears in `allowed_types` where it is accepted.

```python
schema = doc.atomdoc_schema()
# Returns a dict with node types, field tiers (mergeable, atomic,
# opaque, ref), slot definitions, reference declarations (target type,
# cardinality, delete policy), field defaults, and frozen value type
# schemas. ``Field(...)`` constraints such as ``ge``/``le`` are included.
```

The export carries the declarative part of the schema only. Validators
written as Python functions (`@field_validator`, `@model_validator`) do not
travel with it, so a remote client can check shape but not every rule:
the document owner commits, and the owner's validators are the gate. The
same split applies to references: **the schema validates shape, the
document validates integrity.**

## Validation

When `@node` decorates a Pydantic `BaseModel`, the full Pydantic
validation language is available. Validation runs at **transaction commit
time** — not on every field write — so intermediate states don't need to
be valid.

A field's own type is still checked on every write, on plain classes too,
and a value is never trusted because it is already an instance of the
right model: `model_copy(update=...)` and `model_construct(...)` build
instances pydantic never validated, so every model instance in a value —
at any depth — is validated again, by its own class, before it enters the
document. `color.model_copy(update={"r": "x"})` is refused like `{"r": "x"}`.

### Field constraints

```python
@node
class Annotation(BaseModel):
    opacity: float = Field(ge=0.0, le=1.0, default=1.0)
```

### Field validators

```python
@node
class Note(BaseModel):
    text: str = ""

    @field_validator("text")
    @classmethod
    def no_forbidden(cls, v):
        if "FORBIDDEN" in v:
            raise ValueError("forbidden content")
        return v
```

### Cross-field model validators

```python
@node
class Annotation(BaseModel):
    visible: bool = True
    opacity: float = 1.0

    @model_validator(mode="after")
    def check(self):
        if self.visible and self.opacity == 0:
            raise ValueError("visible nodes must have opacity > 0")
        return self
```

Invalid intermediate states within a transaction are fine:

```python
with doc.transaction():
    ann.visible = True
    ann.opacity = 0.0    # invalid here — OK
    ann.visible = False   # fixed before commit
# final state is valid — commit succeeds
```

If validation fails at commit, the entire transaction rolls back.

### Validators and the class's members

A validator may use the class's `ClassVar` tables, constants and helper
methods: they are carried onto the node type and onto the validator
model alike, so `self.ARITY[self.kind]` or `cls._normalize(v)` work
inside a validator as they would on the original class.

### Recovering your own exception

Pydantic reports a `ValueError` raised inside a validator as an entry of
its `ValidationError`, but keeps the original exception object.
`validation_causes(exc)` returns those originals, so an application can
raise one exception type for all of its rules, with the document already
rolled back:

```python
from atomdoc import validation_causes

try:
    with doc.transaction():
        node.kind = "deformable"
except ValidationError as exc:
    cause = validation_causes(exc)[0]
    raise InvariantError(str(cause)) from cause
```

### Plain classes skip validation

`@node` on a plain class (not a `BaseModel`) works without model-level
validation. Per-field type checking still applies.

## The `@node` decorator

`@node` converts any class into a document node type:

```python
@node
class MyNode:
    title: str = ""
    items: Array[OtherNode] = []

@node
class MyNode(BaseModel):       # with Pydantic validation
    title: str = ""

@node("my_custom_type")        # custom type name
class MyNode:
    title: str = ""
```

The node type name defaults to the class name. Methods, properties (with
setters that write through to fields), classmethods, staticmethods and
class constants declared on the class are kept on the node type; a member
or field whose name would shadow the node API (`id`, `delete`, `move`,
`to`, ...) raises a `TypeError` at class creation.

Node classes inherit. A `@node` class whose base is another `@node`
class (or the class that one was made from) becomes a real subclass of
that node type: it inherits the base's fields with their defaults,
factories and `Field` constraints, `isinstance` holds, and a slot typed
`Array[Base]` accepts it. A derived Pydantic source keeps the base's
validators and adds its own. Subclasses are discovered with their base,
so they need no separate registration.

```python
@node
class Shape(BaseModel):
    name: str = ""
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)

@node
class Circle(Shape):
    radius: float = Field(default=1.0, gt=0)

@node
class Canvas:
    shapes: Array[Shape] = []      # accepts Shape and Circle
```

A derived class declares its own `@model_validator` and `@field_validator`
rules too, even though it is no longer a `BaseModel` itself; they run at
commit alongside the inherited ones. Subclassing `AtomNode` directly with
`node_type=` works the same way for inheritance.

A slot may accept several node types, or any node:

```python
@node
class Scene:
    shapes: Array[Circle | Square] = []   # either type
    attachments: Array = []               # any node type
```

The schema export lists a slot's accepted types under `allowed_types`
(`allowed_type` names the one type when there is exactly one).

## Queries

`doc.select(query)` returns the nodes a [JSONPath](https://www.rfc-editor.org/rfc/rfc9535)
query matches, in document order, each once. The query sees the document
as `to_json()` shows it — fields as keys, defaults included, child slots as
arrays — plus `$id` and `$type` on every node, with references as node IDs.
`deref(ref, 'field')` reads a field of the node a reference points at.

```python
doc.select("$.milestones[?@.name == 'launch'].tasks[?@.status != 'done']")
doc.select("$..[?@['$type'] == 'Person']")
doc.select("$..tasks[?deref(@.assignee, 'name') == 'Alice']")

with doc.transaction():                       # select, then edit what was found
    for task in doc.select("$..tasks[?@.status == 'todo']"):
        task.status = "in_progress"
```

`$` is the document root, or the node passed as `node=` (an instance or its
ID); a query given a node stays inside its subtree, though `deref` still
follows references out of it. `dump(node)` and `to_json(node)` take an ID the
same way. An ID that names nothing raises `LookupError` rather than falling
back to the whole document.

```python
doc.select("$.tasks[?@.status != 'done']", node=launch)      # or node=launch.id
```

A query that reaches a value rather than a node (`$..title`) raises
`TypeError` from `select`. `doc.locate(query)` answers it instead, in the
terms an edit needs: a `Location` is a node, a whole field of a node, or a
node's child slot. A match *inside* a field's value — a component of a
frozen value, an element of a list — is located as that field, with the rest
of the path in `inner` and `settable` false, because fields are only ever
written whole: the red channel of a `Color` is readable, never editable alone.

```python
[loc] = doc.locate("$..tasks[?@.title == 'deploy'].estimate.days")
loc.node, loc.field, loc.inner, loc.tier, loc.settable
# (<Task>, "estimate", ("days",), "atomic", False)
```

`doc.dump_selected(query, depth=None, node=None)` is `dump_scope` anchored at
the selected nodes — the part of the document a query names, with stubs for
the rest (see partial replication).

## Editing for a model

`atomdoc.editing` lets a model read and change a document through tools —
MCP or any other transport — without being able to break the rules the
document's types set. It needs the `query` extra.

```python
from atomdoc.editing import DocumentEditor

editor = DocumentEditor(FileStore("documents"), Project)

await editor.read("plan", "$.milestones[?@.name == 'launch']", depth=1)
await editor.edit("plan", [
    {"op": "set", "path": "$..tasks[?@.title == 'deploy'].estimate", "value": {"days": 2}},
    {"op": "set", "path": "$..tasks[?@.title == 'deploy'].status", "value": "done"},
    {"op": "insert", "path": "$.milestones[?@.name == 'launch'].tasks",
     "value": {"$type": "Task", "title": "smoke test"}, "after": "$..tasks[?@.title == 'deploy']"},
])
```

An edit is a list of `set`, `add`, `remove`, `insert`, `move` and `delete`
operations applied in one transaction: all of it lands, or none of it does
and an `EditError` says what to change. The rules it holds a model to:

* **Fields are written whole.** A path inside a frozen value or a list is
  refused, and the error carries the current whole value to resubmit.
* **A write matches exactly one place** unless `expect` says how many (a
  number, or `"all"`), so a filter slightly too broad is refused, not obeyed.
* **Stale decisions are refused, not retried.** `if_current` states a field's
  expected value; `version`, returned by every read, states the document. A
  save that loses a race is reported rather than re-applied.
* **The document's own validators run before commit**, and a failure names
  the node and the operations that touched it.
* **A node still referenced cannot be deleted**; the error lists the
  references to clear first, in the same edit.

`apply_edits`, `read_view` and `describe_schema` do the same on a `Doc` in
memory; `TOOL_DESCRIPTIONS` holds tool descriptions written for a model.
[`examples/mcp_editor.py`](examples/mcp_editor.py) serves a project plan over
MCP with the three generic tools and a domain tool, `complete_task`, built
from the same operations.

## Tree navigation

Navigation goes through the doc:

```python
doc.parent(ann)
doc.next_sibling(ann)
doc.prev_sibling(ann)

for ancestor in doc.ancestors(ann):     # nearest first; ann itself is not included
    ...

for desc in doc.descendants(doc.root):  # pre-order; the root itself is not included
    ...
```

Nodes are pure data — the doc owns the tree structure.

## Field tiers

The tier is inferred automatically from the type annotation:

| Tier | Python type | Behavior |
|------|-------------|----------|
| **Mergeable** | `str`, `int`, `float`, `bool` | One operation per field. Concurrent edits to different fields merge. |
| **Atomic** | `frozen=True` Pydantic model | Replaced as a unit. Last-write-wins on conflict. |
| **Opaque** | `bytes` | Stored as base64, not diffed or merged. |
| **Atomic** | union of `frozen=True` models | A tagged union of values. Still one value, replaced as a unit. |
| **Ref** | `Ref[T]`, `list[Ref[T]]` | A node ID. Replaced as a unit; referential integrity checked at commit. |
| **Mergeable** | `Literal[...]`, `list[...]`, `tuple[...]`, `dict[str, ...]`, `JsonValue` | One field, one operation: the whole value is written per edit (a list of models serializes each element). |

`Array[T]` is not a field tier: it is a child slot, taken out of the state
before fields are classified, with its own per-node insert, delete, and
move operations.

Bulk data (a large image, a mesh, an external store) should not go in a
`bytes` field: the opaque tier is copied into every snapshot and patch
that touches it. Store a [`Handle`](#handles) instead, so undo and sync
move only the handle.

## Extensions

Bundle node types with a registration hook. `register` receives the
document during construction and may register normalizers, attach change
listeners, and mutate the document:

```python
from atomdoc import Extension

def register(doc):
    def ensure_has_page(diff):
        if not doc.root.pages:
            doc.root.pages.append(doc.create_node(Page))

    doc.on_normalize(ensure_has_page)

ext = Extension(nodes=[Page, Annotation], register=register)

doc = Doc(Document, extensions=[ext])   # a root class (fields at their defaults) or an instance
assert len(doc.root.pages) == 1  # normalizers run on construction
```

Normalizers run after mutations and before the change event, and once
when the document is constructed or restored so invariants hold from the
start. Nothing done during construction enters undo history. In strict
mode (the default), normalizers run twice to verify idempotency.

`Extension(normalize=fn)` is a shorthand for registering one normalizer
that does not need a reference to the document.

## Node IDs

Document IDs are lowercase ULIDs by default, and child nodes get compact
IDs derived from the root's creation timestamp. Supply a
`NodeIdGenerator` to change this:

```python
from atomdoc import NodeIdGenerator

gen = NodeIdGenerator(
    generate=lambda: str(uuid.uuid4()),
    validate=lambda s: len(s) == 36,
)
doc = Doc(Page(), node_id_generator=gen)
```

Without `extract_time`, `generate` is used for every node and every ID is
validated on `Doc.restore`. With `extract_time` (returning milliseconds
since the epoch), child nodes keep the compact scheme and only the
document ID is validated. A session accepts whatever node IDs a client
mints in its `op` frames (a thick client generates its own); only
uniqueness within the document is enforced.

All peers of a document must use the same ID scheme. Node IDs travel
inside operations, and a validating generator rejects operations that
carry IDs it does not recognize: `Doc.restore` raises, and
`apply_operations` drops the offending operation set.

## Performance

`benchmarks/bench.py` times Slicer-like scenes (transforms with
matrices and parent references, volumes with references and handles) at
several sizes and prints per-item cost and the scaling ratio between
sizes; `tests/test_scaling.py` asserts that the core operations stay
linear. On a laptop a node costs on the order of 10 microseconds to
create, a field write a few microseconds, a dump or restore a few
microseconds per node.

Things to know when a document gets large:

- Children are a linked list. Iterate them (`for v in root.volumes`) or
  take `list(root.volumes)` once; `len()` walks the list, and `[i]` is
  cheap only for a sequential scan.
- A mergeable field is written as a unit: assigning a 10,000-point list
  serializes the whole list twice (inverse and forward patch). Keep bulk
  data behind a handle.
- Every commit runs model validation for the nodes it touched and copies
  its operations for the change event; batch related writes in one
  transaction.
- A session serializes a broadcast once per client. Snapshots on connect
  are the whole document.

## Development

```bash
uv sync
uv run pytest
uv run ruff check src tests benchmarks
```
