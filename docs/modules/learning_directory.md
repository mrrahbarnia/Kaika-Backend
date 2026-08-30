# Learning Directory Bounded Context

## Status

Approved domain specification for the Learning Directory bounded context.

## Responsibility and Ownership

Learning Directory owns the deployment-managed reference data used to classify and
describe planned learning: the hierarchical catalog, instructors, standalone
resources, their stable identifiers, lifecycle state, and independent dataset
versions. It does not own Study sessions, Study Planning blocks, authentication,
user preferences, or frontend hierarchy construction.

The three datasets are defined by trusted code manifests. There are no runtime
mutation APIs. Deploying changed manifests is the administration boundary, so
Identity platform roles have no directory-specific runtime permission.

## Catalog Items

- Catalog item IDs are stable UUIDv7 values and unique in the manifest.
- Each item has an optional parent ID and a non-empty name of at most 255 characters.
- Every parent occurs in the same manifest and the hierarchy is acyclic.
- Parent relationships are immutable after first persistence; names may change.
- An ID absent from the manifest is soft-retired. Returning IDs are restored only
  with their original parent.

## Instructors and Resources

- Instructor and resource IDs are stable UUIDv7 values and unique within their
  respective manifests. Display names are non-empty and at most 255 characters;
  duplicate names are allowed because UUIDs are authoritative.
- Every instructor is associated with one or more unique catalog item IDs. Every
  referenced ID must occur in the desired catalog manifest. Invalid complete
  manifests fail startup before persistence.
- Instructor associations are replaced with the exact manifest set during a real
  instructor change. Resources deliberately have no catalog association.
- Entries absent from their manifest are soft-retired and hidden from active reads.
  A returning stable ID is restored with its current manifest name and associations.

## Reconciliation, Versioning, and Concurrency

Startup validates all manifests and reconciles them atomically in one PostgreSQL
transaction. A singleton directory-state row contains independent catalog,
instructor, and resource versions. Each version increments exactly once only when
its corresponding public dataset changes; a no-op remains unchanged.

Concurrent startup reconciliation acquires the state row first with `FOR UPDATE`
and a one-second lock timeout, then holds it until the transaction commits. The
protected invariant is that manifest rows, all affected versions, and Outbox facts
change atomically and each dataset advances at most once for one desired state.
Contention is limited to concurrent process startup. Keys and upserts prevent row
duplicates but cannot alone protect the multi-table diff/version/event invariant;
compare-and-set retry was rejected as unnecessary complexity for this startup-only
workflow. A timeout aborts and rolls back startup, and acquiring the single row
first prevents inconsistent lock ordering and deadlocks.

Changed datasets record `CatalogItemsReconciled`, `InstructorsReconciled`, or
`ResourcesReconciled` schema-version-1 facts and Outbox rows in the same transaction.

## Public Application Contract

Learning Directory exposes an application-owned `CatalogItemLookup` that reports
whether one item or a bulk set is active. Approved consumers translate UUIDs into
their own domain identifiers, persist no cross-context foreign keys, and never
import directory domain objects, repositories, or ORM mappings.

Study may call the single-item operation when starting a categorized session. Study
Planning may call the bulk operation when validating all study blocks in a complete
daily plan. Any active catalog node is valid.

Learning Directory also exposes a narrow application-owned reference lookup for
bulk active resource IDs and bulk active instructor IDs. Study Planning uses at
most one call per dataset while validating a complete plan. Instructor eligibility
requires active existence only; catalog association is not part of this contract.

## HTTP API

Anonymous endpoints return complete active datasets as flat top-level arrays:

- `GET /v1/learning-directory/catalog-items` returns `id`, `parent_id`, and `name`.
- `GET /v1/learning-directory/instructors` returns `id`, `name`, and sorted
  `catalog_ids`.
- `GET /v1/learning-directory/resources` returns `id` and `name`.

Responses use independent strong ETags: `"catalog-items-vN"`, `"instructors-vN"`,
and `"resources-vN"`, with `Cache-Control: no-cache`. A matching `If-None-Match`
returns `304 Not Modified` without a body. The state-row shared read lock keeps the
selected version and rows consistent. Each query checks its version first and does
not load dataset rows when the supplied ETag is current.

The former `/v1/learning-catalog` endpoint and Python package are intentionally
removed without compatibility aliases. Deployments must drain non-terminal
`LearningCatalogReconciled` Outbox records before installing this breaking version;
terminal historical rows remain retained.
