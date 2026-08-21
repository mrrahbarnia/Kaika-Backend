# Course Bounded Context

## Status

Approved domain specification for the Course bounded context.

## Responsibility and Boundary

Course owns published learning curricula, free enrollment, ordered learner
progress, curricular missions, question banks, test attempts, and PDF question
imports. Course missions are learning activities and are not Gamification-owned
achievements or recovery challenges. Course stores Identity-owned user identifiers
without foreign keys and never reads Identity tables. It emits progression facts but
does not grant XP, process payments, or call another bounded context directly.

## Curriculum

A course is `DRAFT`, `PUBLISHED`, or terminal `ARCHIVED`. Administrators may edit
only drafts. Publication requires a non-empty course, positive contiguous unit
orders, at least one mission per unit, positive contiguous mission orders, supported
mission types, and valid type-specific content. Publication freezes curriculum and
question assignments. Archiving removes public discovery and new enrollment while
already enrolled learners may finish.

Every mission is required. Mission type keys are ordinary strings persisted in a
VARCHAR and resolved by a code-owned registry. MVP types are `memorization` and
`test`. Memorization configuration is versioned JSONB containing bounded
frontend-rendered blocks. Test questions are relational and never stored in JSONB.

An early-access unit bypasses enrollment and previous-unit gates, while its missions
still advance locally in order. An early-access mission bypasses every gate for that
mission only. Completing an override never skips prerequisites for later ordinary
content. Anonymous callers can read available early content, but authentication is
required to persist progress.

## Enrollment and Progress

Enrollment is free, explicit, and idempotent. A learner-course progress row may be
created before enrollment to retain authenticated early-access completion.
Completing every mission completes its unit. Completing every unit completes the
course only after enrollment; enrollment may therefore complete a course
immediately. Unique records and a locked learner-course row fence concurrent
completion and event emission.

Memorization completes through acknowledgement. A test attempt contains the fixed,
ordered questions assigned to its mission, exposes no correctness before submission,
and is submitted once with one option per question. Full submission completes the
mission regardless of score, returns feedback, and becomes immutable. Identical
submission retries are idempotent and conflicting retries fail. Learners may create
unlimited submitted practice attempts but only one open attempt at a time.

## Question Banks and PDF Imports

Administrators create draft question batches manually or through a PDF import. A
question has a prompt, string difficulty, optional page provenance, exactly four
ordered options, and one correct option. Draft questions may be corrected or
rejected. Publishing a valid batch freezes it and its questions.

PDFs are private objects in configured S3-compatible storage. Course persists an
opaque object key, original filename, size, SHA-256, parser-version key, and safe
status/error details. `CoursePdfImportRequested` is handled asynchronously by the
Events worker. The parser registry intentionally starts empty until a real PDF
layout is approved. Unsupported or invalid content becomes a durable failed import
and emits `CoursePdfImportFailed`; transient infrastructure failures also remain
retryable through normal Outbox delivery. Administrators may re-request a failed
import.

A successful parser creates a draft batch and emits `CoursePdfImportSucceeded`.
Publishing that batch requests idempotent object deletion. The object is deleted
asynchronously while provenance remains in PostgreSQL.

## Events and Transactions

Course emits schema-version-1 `CoursePublished`, `CourseArchived`,
`UserEnrolledInCourse`, `CourseMissionCompleted`, `CourseUnitCompleted`,
`CourseCompleted`, `CoursePdfImportRequested`, `CoursePdfImportSucceeded`,
`CoursePdfImportFailed`, `QuestionBatchPublished`, and `CoursePdfSourceDeleted`.
Aggregate changes and Outbox records commit in one PostgreSQL transaction. Course's
import and cleanup handlers are idempotent and tolerate at-least-once delivery.

## HTTP Access

Published courses are publicly discoverable. Curriculum detail is actor-aware and
reports access/completion without leaking correct test options. Learner mutations
require authentication. All curriculum, question-bank, import, publication, and
archive mutations require an Identity-authenticated platform administrator.

