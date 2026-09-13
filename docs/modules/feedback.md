# Feedback Bounded Context

## Status

Approved MVP domain specification for Feedback.

## Responsibility and Boundary

Feedback owns immutable client feedback submissions and their administrative read
model. A submission contains a Feedback-owned identifier, optional submitting user
identifier, normalized text, and its UTC creation timestamp.

Identity owns authentication, account roles, and user lifecycle. Feedback accepts
the authenticated user identifier supplied by the HTTP boundary, stores it without
a foreign key, and never reads Identity tables. A stored user identifier is an
informational snapshot and remains on the submission if the Identity account later
changes or is removed.

## Submission Rules

Feedback text is stripped of leading and trailing whitespace and must contain
between 1 and 4000 characters after normalization. Submissions are immutable and
retained indefinitely in the MVP. Feedback has no status, replies, categories,
deletion workflow, domain events, or Outbox integration.

## HTTP API

Anonymous and authenticated callers may create feedback through
`POST /v1/feedback`. Anonymous submissions have no user identifier. When a valid
access token is supplied, the token's user identifier is stored. A supplied invalid
token is rejected rather than treated as anonymous.

Platform administrators may list submissions through `GET /v1/feedback`.
Submissions are ordered newest first and use an opaque cursor plus a bounded limit.
Ordinary users and counselors cannot list feedback. The MVP includes no anonymous
rate limiter.
