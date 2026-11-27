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

- In this Upper-Secondary MVP version, the sole education stage is `UPPER_SECONDARY` (متوسطه دوم). Grades 10, 11, and 12 belong to this stage.
- Academic tracks are `MATHEMATICS` (ریاضی), `EXPERIMENTAL_SCIENCES` (تجربی), and
  `HUMANITIES` (انسانی). Every upper-secondary grade requires exactly one of the three tracks.
- A curriculum is the selectable academic combination of one grade and its track. The manifest contains 9 upper-secondary grade/track combinations (3 grades $\times$ 3 tracks).
- **Static In-Memory Architecture**:
  - The academic structure (1 stage, 3 grades, 3 tracks, and 9 curricula) is held as an in-memory canonical domain registry in code (`AcademicStructureRegistry`).
  - Validation, context retrieval, and selectable curriculum resolution operate in memory ($O(1)$) without querying SQL database tables.
  - The dynamic association between curricula and catalog items (`learning_directory_curriculum_catalog_items`) remains persisted in PostgreSQL and is reconciled via the manifest sync process.
- **Grade 12 Retrospective Study Rule (Konkur Invariant)**:
  - Grades 10 and 11 students can only select curriculum items belonging strictly to their assigned grade and track.
  - Grade 12 students are permitted to select curriculum items across Grades 10, 11, and 12 within their assigned track.
- IDs and machine-readable codes are stable and unique. References, ordering,
  stage membership, curriculum combinations, and the stage/track rule are
  validated before reconciliation. A deterministic manifest revision is shipped
  with the backend and may be copied into frontend bundles for drift detection;
  backend validation remains authoritative.
- A curriculum directly associates with selected course-level catalog nodes. Its relevant
  active catalog set is the direct nodes plus their active descendants and active
  ancestors. Including ancestors preserves a complete hierarchy and permits
  callers to resolve a selected section to its containing chapter and course.

## Catalog Items

- Catalog item IDs are stable UUIDv7 values and unique in the manifest.
- The catalog enforces a strict 3-tier operational hierarchy:
  - `SUBJECT` (موضوع, e.g. ریاضی, فیزیک) - root grouping (no parent).
  - `COURSE` (درس / کتاب درسی, e.g. حسابان ۲, ریاضی یازدهم) - parent is `SUBJECT`.
  - `CHAPTER` (فصل, e.g. مثلثات, حد بی‌نهایت) - parent is `COURSE`.
  - `SECTION` (بخش / گفتار, e.g. روابط مثلثاتی, حد در بی‌نهایت) - parent is `CHAPTER`.
- Operational selection across Study, Study Planning, and Exam Analysis requires selecting down to the leaf `SECTION` level.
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
active catalog IDs and details in bulk (`CatalogItemDetails`, including each node's
non-null root `subject_id` and `subject_name`). Approved consumers translate UUIDs
into their own domain identifiers, persist no cross-context foreign keys, and never
import directory domain objects, repositories, or ORM mappings.

It also exposes an application-owned `CurriculumLookup` for explicitly approved,
transaction-scoped calls. The contract determines whether a curriculum is currently
selectable, validates hierarchical course/section/topic nodes, and retrieves academic
context (`grade_ordinal`, `track_code`). Identity uses selectability during registration
and curriculum changes. Study Planning and Exam Analysis combine this lookup with
Identity's `StudentCurriculumLookup`; neither consumer reads Learning Directory or
Identity tables directly.

CounselorRelations may use the lookup's bulk grade operation for its assigned-student
filter. Every requested grade must be active; an invalid set is rejected as a whole.
The result includes every retained curriculum associated with those grades, including
soft-retired curricula that may still be held by existing students.

Study Planning calls `validate_section_leaves` in batch when planning sessions,
enforcing leaf-level section selections within the student's allowed curriculum tree.
Exam Analysis calls `validate_subject_sections` for batch subject-to-section
validation (`SUBJECT -> COURSE -> CHAPTER -> SECTION`) within the curriculum's
selectable courses.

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
