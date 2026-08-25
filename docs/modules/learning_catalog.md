# Learning Catalog Bounded Context

## Status

Approved domain specification for the Learning Catalog bounded context.

## Responsibility and Ownership

Learning Catalog owns the deployment-managed hierarchy used to classify study
sessions. It owns catalog item identifiers, immutable parent relationships, names,
active/deleted state, and the global dataset version. It does not own Study sessions,
authentication, user preferences, or frontend tree construction.

The catalog is defined by one trusted code manifest. There are no runtime mutation
APIs. Deploying a changed manifest is the administration boundary, so Identity's
platform roles have no catalog-specific runtime permission.

## Catalog Model and Invariants

- Catalog item IDs are stable UUIDv7 values and must be unique in the manifest.
- A catalog item has an optional parent ID and a non-empty name of at most 255
  characters.
- Every parent must occur in the same manifest, and the resulting graph must be
  acyclic.
- Parent relationships are immutable after an ID is first persisted. Only the name
  may change.
- An existing ID absent from the manifest is soft-deleted. Its historical identity
  remains available to other contexts that previously stored the ID.
- A soft-deleted ID that returns with its original parent is reactivated and adopts
  the manifest name.
- The frontend owns hierarchy construction, display ordering, and selection UX.

## Reconciliation and Versioning

Application startup validates the entire manifest, then reconciles it in one
PostgreSQL transaction. Concurrent startup attempts serialize on the singleton
catalog-state row. The transaction batches inserts/updates, soft-deletes absent
active rows, and increments the global version exactly once when any real change is
made. A no-op reconciliation leaves the version unchanged.

The state row begins at version 0. The initial manifest reconciliation advances it
to version 1. A changed reconciliation records one `LearningCatalogReconciled`
domain event and its Outbox row in the same transaction. Invalid manifests and
immutable-parent conflicts fail startup without partial changes.

## Public Application Contract

Learning Catalog exposes a narrow application-owned lookup that tells an approved
consumer whether an item ID is active. The implementation may use the caller's
transaction to prevent a selected row from being soft-deleted before the consuming
write commits. Consumers must not import Learning Catalog domain objects,
repositories, ORM mappings, or query its tables.

Study is explicitly approved to call this contract when an optional catalog ID is
provided while starting a session. Study translates the UUID into its own
`CatalogId`, persists only that selected ID, and creates no cross-context foreign
key. Any active catalog node is valid.

## HTTP API

Anonymous `GET /v1/learning-catalog` returns the active dataset as a top-level flat
JSON array. Each item contains only `id`, `parent_id`, and `name`.

Responses include `ETag: "catalog-vN"` and `Cache-Control: no-cache`. A matching
`If-None-Match` returns `304 Not Modified` with no body. The dataset version and
rows are read consistently under the catalog-state read lock. The query checks the
singleton version first and does not query catalog items when the supplied ETag is
current.
