# Learning Directory Bounded Context

## Status

Approved domain specification for the Learning Directory bounded context.

## Responsibility and Ownership

Learning Directory owns the deployment-managed reference data used to classify and
describe planned learning: the academic structure, hierarchical catalog,
instructors, standalone resources, their stable identifiers, lifecycle state, and
independent dataset versions. Academic structure comprises education stages,
grades, academic tracks, valid curricula, and curriculum-to-catalog relevance. It
does not own student selections, Study sessions, Study Planning blocks,
authentication, user preferences, or frontend hierarchy construction.

The datasets are defined by trusted, read-only JSON manifests bundled with the
Learning Directory package. Catalog manifests are partitioned into subject-based
fragments and combined in deterministic filename order; academic structure,
instructors, and resources each have their own manifest. There are no runtime
mutation APIs. Deploying changed manifests is the administration boundary, so
Identity platform roles have no directory-specific runtime permission.

Infrastructure strictly parses the bundled files into typed domain manifest items,
rejecting missing files, unsupported schema versions, malformed values, and unknown
fields. The complete combined datasets are then checked by the domain validators
before any Learning Directory persistence occurs. File boundaries are organizational
only: cross-file uniqueness, hierarchy, references, and all other invariants apply to
the complete desired manifest.

## Academic Structure and Curricula

- Education stages are `ELEMENTARY` (ابتدایی), `LOWER_SECONDARY` (متوسطه اول),
  and `UPPER_SECONDARY` (متوسطه دوم). Grades one through twelve belong to stages
  1–6, 7–9, and 10–12 respectively.
- Academic tracks are `MATHEMATICS` (ریاضی), `EXPERIMENTAL_SCIENCES` (تجربی), and
  `HUMANITIES` (انسانی). Grades 1–9 prohibit a track. Grades 10–12 require exactly
  one of the three tracks.
- A curriculum is the selectable academic combination of one grade and its
  permitted track. The default manifest therefore contains 18 curricula: nine
  untracked grades and nine upper-secondary grade/track combinations.
- IDs and machine-readable codes are stable and unique. References, ordering,
  stage membership, curriculum combinations, and the stage/track rule are
  validated before reconciliation. A deterministic manifest revision is shipped
  with the backend and may be copied into frontend bundles for drift detection;
  backend validation remains authoritative.
- A curriculum may directly associate with selected catalog nodes. Its relevant
  active catalog set is the direct nodes plus their active descendants and active
  ancestors. Including ancestors preserves a complete hierarchy and permits
  callers to resolve a selected topic to its containing subject.
- An absent curriculum is soft-retired and excluded from new assignment. Its
  definition and last catalog associations remain resolvable for existing holders.
  Returning IDs restore the same structural identity. Stage, grade, and track rows
  also carry lifecycle metadata, while the supported manifests currently require
  all three stages, all twelve grades, and all three tracks.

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
instructor, resource, and academic-structure versions. Each version increments
exactly once only when its corresponding public dataset changes; a no-op remains
unchanged. Academic definitions and curriculum/catalog associations reconcile in
that same transaction and under the same startup lock.

Concurrent startup reconciliation acquires the state row first with `FOR UPDATE`
and a one-second lock timeout, then holds it until the transaction commits. The
protected invariant is that manifest rows, all affected versions, and Outbox facts
change atomically and each dataset advances at most once for one desired state.
Contention is limited to concurrent process startup. Keys and upserts prevent row
duplicates but cannot alone protect the multi-table diff/version/event invariant;
compare-and-set retry was rejected as unnecessary complexity for this startup-only
workflow. A timeout aborts and rolls back startup, and acquiring the single row
first prevents inconsistent lock ordering and deadlocks.

Changed datasets record `CatalogItemsReconciled`, `InstructorsReconciled`,
`ResourcesReconciled`, or `AcademicStructureReconciled` schema-version-1 facts and
Outbox rows in the same transaction.

## Public Application Contract

Learning Directory exposes an application-owned `CatalogItemLookup` that reports
whether one item or a bulk set is active. Approved consumers translate UUIDs into
their own domain identifiers, persist no cross-context foreign keys, and never
import directory domain objects, repositories, or ORM mappings.

It also exposes an application-owned `CurriculumLookup` for explicitly approved,
transaction-scoped calls. The contract determines whether a curriculum is currently
selectable, whether a retained curriculum definition exists, and which active
catalog IDs or item records are relevant, optionally restricted by catalog type.
Identity uses selectability during registration and curriculum changes. Study
Planning and Exam Analysis combine this lookup with Identity's
`StudentCurriculumLookup`; neither consumer reads Learning Directory or Identity
tables directly.

CounselorRelations may use the lookup's bulk grade operation for its assigned-student
filter. Every requested grade must be active; an invalid set is rejected as a whole.
The result includes every retained curriculum associated with those grades, including
soft-retired curricula that may still be held by existing students.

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
- `GET /v1/learning-directory/academic-structure` returns ordered active stages,
  their grades and valid curricula, the active track definitions, the deterministic
  manifest revision, and the academic dataset version.
- `GET /v1/learning-directory/curricula/{curriculum_id}/catalog-items` returns the
  flat active catalog hierarchy relevant to the curriculum. Unknown curriculum IDs
  are not found; retained retired curricula remain resolvable for existing holders.

Responses use independent strong ETags: `"catalog-items-vN"`, `"instructors-vN"`,
and `"resources-vN"`, with `Cache-Control: no-cache`. A matching `If-None-Match`
returns `304 Not Modified` without a body. The state-row shared read lock keeps the
selected version and rows consistent. Each query checks its version first and does
not load dataset rows when the supplied ETag is current.

Academic structure uses `"academic-structure-vN"`. Curriculum-filtered catalog
responses use an ETag containing both the catalog and academic-structure versions,
because either dataset can change the result.

The former `/v1/learning-catalog` endpoint and Python package are intentionally
removed without compatibility aliases. Deployments must drain non-terminal
`LearningCatalogReconciled` Outbox records before installing this breaking version;
terminal historical rows remain retained.
