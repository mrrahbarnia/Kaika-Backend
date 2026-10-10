# Explicit HTTPResponse Generic Construction Plan

## Goal

Make every router response constructor state the same payload type already declared
by its route response model and function return annotation:

```python
return HTTPResponse[dtos.ProfileOut](
    success=True,
    message="Gamification profile retrieved.",
    data=_profile_out(view),
)
```

For an envelope without response data, use `HTTPResponse[None](...)`. Preserve
other scalar or union payloads exactly, such as `HTTPResponse[str](...)` and
`HTTPResponse[dtos.SessionOut | None](...)`.

## Confirmed Scope

### Active router code

Replace the 64 bare `HTTPResponse(...)` return constructors whose enclosing route
already declares `HTTPResponse[T]` in:

- `src/modules/gamification/entrypoint/api/v1/router.py` (4)
- `src/modules/identity/entrypoint/api/v1/router.py` (14)
- `src/modules/notifications/entrypoint/api/v1/router.py` (4)
- `src/modules/ranking/entrypoint/api/v1/router.py` (3)
- `src/modules/study/entrypoint/api/v1/router.py` (23)
- `src/modules/study_planning/entrypoint/api/v1/router.py` (16)

Use the enclosing function's existing return annotation as the source of the
constructor type argument. Do not change DTOs, route behavior, messages, data
mapping, status codes, or error handling.

The active constructors in Counselor Relations, Exam Analysis, and Feedback
already comply. They will be verified but not rewritten.

### Commented route templates

Update all 22 commented bare-constructor examples so future activation does not
reintroduce the mismatch:

- `src/modules/course/entrypoint/api/v1/router.py` (20)
- `src/modules/notifications/entrypoint/api/v1/router.py` (2)

Derive each type argument from the commented route's existing response model and
return annotation. Use `None` for no-data envelopes.

### Durable documentation

Add a global router convention to `AGENTS.md` under the FastAPI route/decorator
rules:

- the concrete constructor must be parameterized as `HTTPResponse[T](...)`;
- `T` must match both `response_model=HTTPResponse[T]` and the handler return
  annotation;
- no-data success envelopes must use `HTTPResponse[None](...)` rather than a bare
  constructor.

Add the same concise entrypoint/API implementation rule to every business-module
specification, placed in its existing API/HTTP/entrypoint section where one exists,
or in a small API-entrypoint subsection where it does not:

- `docs/modules/counselor_relations.md`
- `docs/modules/course.md`
- `docs/modules/exam_analysis.md`
- `docs/modules/feedback.md`
- `docs/modules/gamification.md`
- `docs/modules/identity.md`
- `docs/modules/learning_directory.md`
- `docs/modules/notifications.md`
- `docs/modules/ranking.md`
- `docs/modules/study.md`
- `docs/modules/study_planning.md`

`docs/modules/events.md` is excluded because Events is an approved coordination
module and has no business-module HTTP router contract.

## Existing-Work Safeguards

The worktree already contains unrelated in-progress changes, including changes in
three module specifications and compliant router edits. Preserve those changes.
Apply only minimal line-level edits around response constructors and additive
documentation paragraphs. Do not format or rewrite whole files.

No test file will be created or edited because the project owner has not authorized
test changes for this task.

## Verification

1. Parse all active `src/modules/*/entrypoint/api/v1/router.py` files and assert
   that every returned `HTTPResponse` call is a parameterized subscript.
2. Compare every active constructor type with its enclosing function return
   annotation and route `response_model`.
3. Search commented route templates and assert that no commented
   `return HTTPResponse(` remains.
4. Run Ruff checks on all changed Python router files.
5. Run the configured strict mypy check for the changed router modules (or the
   repository-wide command if that is the established invocation).
6. Generate the FastAPI OpenAPI schema and verify affected operations still expose
   their existing success/error schemas and statuses. This change should not alter
   the schema; the check guards against accidental generic mismatches.
7. Review `git diff --check` and the final diff to confirm no unrelated work was
   modified.

## Expected Result

All current and dormant router examples instantiate the response envelope with an
explicit payload generic, and both global and per-module documentation make this a
standing implementation requirement.
