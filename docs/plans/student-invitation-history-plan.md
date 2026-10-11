# Student Invitation History and Status Filter Plan

## Goal

Change `GET /v1/counselor-relations/invitations/sent` so an authenticated
student sees their complete sent-invitation history by default and may narrow the
result to one lifecycle status with an optional `status` query parameter.

The accepted API contract is:

- omitting `status` returns invitations in every status;
- supplying `status` accepts exactly one `InvitationStatus` value:
  `pending`, `accepted`, `rejected`, or `cancelled`;
- results remain ordered by `(created_at DESC, invitation_id DESC)` and use the
  existing opaque cursor pagination;
- the counselor/administrator `invitations/received` endpoint remains an
  actionable pending-only inbox.

This deliberately changes the approved pending-only student read contract in
`docs/modules/counselor_relations.md`. Update that specification before changing
the implementation so documentation and code remain aligned.

## Existing Behavior and Reused Patterns

The current behavior is enforced at three levels rather than only in the route:

- the module specification says students list pending sent invitations;
- `CounselorRelationQueryService.list_sent` calls the pending-only repository
  operation;
- `CounselorRelationRepository.list_pending_by_student` always adds
  `status = PENDING`.

Reuse the established optional single-status filter shape from the Exam Analysis
list API: expose an enum-typed optional FastAPI query parameter, pass it through
the application query service, and add the SQL predicate only when the value is
present. Reuse the existing invitation enum directly because its lowercase
`StrEnum` values are already the public response representation and every member
is valid for students to request.

No domain behavior, aggregate hydration, invitation decisions, events, or Outbox
contracts change. This is a read/API contract change only.

## Implementation

### 1. Update the approved module contract

Edit `docs/modules/counselor_relations.md` to state that students may list all
sent invitations and optionally filter the list to one lifecycle status. Retain
the pending-only wording for counselors and administrators receiving actionable
invitations.

Document that omission means all statuses so frontend consumers do not interpret
the parameter as having an implicit `pending` default.

### 2. Add the student history access path

In `src/modules/counselor_relations/infra/db_models.py`, add a non-partial B-tree
index over:

```text
student_id, created_at DESC, id DESC
```

This supports the unfiltered default query and its keyset cursor. Keep the
existing partial pending indexes and uniqueness indexes unchanged. In particular,
the existing pending student index remains useful for `status=pending`; the new
history index also gives terminal-status filters a student-bounded access path
without adding one index per status.

Create the next Alembic revision after `b6d8f0a2c314` to add the same index on
upgrade and drop only that index on downgrade. Use the same explicit descending
column expressions and naming conventions as the existing invitation indexes.

### 3. Generalize only the student repository query

Replace the student-specific pending repository operation with a clearly named
student invitation list operation accepting:

```python
status: domain.InvitationStatus | None
```

Always constrain by `student_id`. Add a status predicate only when `status` is
not `None`, then delegate ordering, cursor comparison, and limiting to the
existing `_invitation_page` helper.

Do not generalize or change `list_pending_by_counselor`; the received endpoint
continues to return only actionable records.

### 4. Thread the filter through the query service

Add the same optional status keyword argument to
`CounselorRelationQueryService.list_sent` and pass it to the repository. Preserve
the existing cursor decoding, bounded-context identifier conversion,
`limit + 1` pagination, view mapping, and next-cursor construction.

The cursor remains valid across filtered and unfiltered calls at the data-model
level, but—as with ordinary keyset APIs—clients must keep the selected filter
unchanged while following a page cursor. State that expectation in the query
parameter/cursor OpenAPI descriptions if it is not already apparent.

### 5. Update the HTTP contract and OpenAPI

In `src/modules/counselor_relations/entrypoint/api/v1/router.py`:

- add an optional enum-typed parameter exposed under the query name `status`;
- default it to `None`, meaning all statuses;
- give it a frontend-useful OpenAPI description;
- pass it into `list_sent`;
- change the success `response_description` and response message from “Pending
  sent invitations retrieved” to “Sent invitations retrieved”;
- keep the explicit status code, response model, summary, authentication and
  authorization behavior;
- retain the documented `422` response, which covers an unsupported enum value.

No DTO shape change is needed: `InvitationOut` already exposes status and both
timestamps with the correct domain types.

## Authorized Test Changes

Update the existing CounselorRelations E2E workflow test; do not create an
isolated application/repository/router test suite.

Cover the observable contract through the real HTTP application and PostgreSQL:

1. Before decisions, verify the omitted filter returns both pending invitations.
2. After one invitation wins and the competitor is canceled, verify the omitted
   filter retains both historical invitations with the expected `accepted` and
   `cancelled` statuses.
3. Verify `status=accepted`, `status=cancelled`, and `status=pending` each return
   only the requested lifecycle state, including an empty pending result after
   assignment.
4. Use the existing rejected-student flow to verify a rejected invitation remains
   visible in unfiltered history and `status=rejected` while a later invitation
   may be pending.
5. Verify an unknown status returns FastAPI's documented `422` validation body.
6. Update the concurrent race assertion that currently expects an empty sent
   inbox; under the new contract it must assert persisted history without assuming
   which concurrently attempted invitation creation outcome won.
7. Extend the existing OpenAPI assertions to confirm the optional `status`
   parameter contains all four enum values, is not required, and that the success
   and `422` response documentation remain accurate.

Keep counselor/administrator received-invitation assertions pending-only to guard
against unintentionally broadening that endpoint.

## Existing-Work Safeguards

The worktree already contains substantial in-progress CounselorRelations,
Identity, Notifications, migration, and test changes, including edits to every
primary file touched by this feature. Treat all of those changes as project-owner
work:

- inspect the current contents again immediately before each edit;
- make narrow additive edits rather than replacing whole files;
- base the new migration on the current `b6d8f0a2c314` head;
- preserve every existing `# # type: ignore` comment exactly;
- do not rewrite unrelated assertions or documentation;
- review the final diff against the pre-existing working tree so this feature's
  changes can be distinguished from unrelated work.

## Verification

1. Run Ruff on the changed CounselorRelations Python files, migration, and
   authorized E2E test.
2. Run the configured strict mypy command for the changed source modules (or the
   repository-wide command when that is the established invocation).
3. Apply the full Alembic chain to PostgreSQL and run `alembic check` through the
   existing CounselorRelations E2E setup.
4. Run the CounselorRelations domain and E2E suites. Domain tests should remain
   unchanged because no domain rule changes.
5. Generate `app.openapi()` and verify the sent-invitations operation has the
   correct success response, documented authentication/authorization/validation
   failures, and optional four-value status parameter.
6. Against the E2E PostgreSQL instance, use `EXPLAIN (ANALYZE, BUFFERS)` for the
   unfiltered student-history query and representative status-filtered query to
   confirm the intended index access. If the tiny fixture causes PostgreSQL to
   prefer a sequential scan, also inspect the plan with sequential scans disabled
   only as a diagnostic proof of index eligibility; do not change runtime
   settings.
7. Run `git diff --check` and inspect the scoped diff for accidental changes to
   the owner's existing work.

## Expected Result

Students receive durable invitation history by default and can request one status
without a second endpoint or a new representation type. Counselor/admin inboxes
remain pending-only, pagination stays stable, OpenAPI describes the behavior
fully, and PostgreSQL has an index aligned with the new default read path.
