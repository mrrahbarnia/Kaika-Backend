# Ranking Bounded Context

## Status

Approved V1 domain specification for the Ranking bounded context.

## Responsibility and Boundary

Ranking owns room leaderboard definitions, room and membership projections used for
leaderboard access, metric contributions, ranking rules, and leaderboard queries.
It stores foreign room, user, and Study-session identifiers, but never reads or
mutates Identity or Study tables. Study remains the authority for rooms,
memberships, and sessions; Ranking consumes its public events asynchronously.

Ranking does not own authentication, user names, room administration, Study
sessions, XP, streaks, achievements, or room metadata. V1 publishes no events and
uses no Redis state.

## Leaderboards

Every projected Study room has one enabled `OVERALL_STUDY_TIME` leaderboard. A
leaderboard definition is separate from its metric contribution data so later
consistency, progression, and contribution leaderboards can reuse room access,
membership projection, period calculation, pagination, and delivery idempotency
while owning metric-specific policies and tables.

The V1 leaderboard returns user identifiers only. It must not query Identity or
copy names from Identity without a separately approved public event contract.

## Membership and Access

- Only active room members and platform administrators may read a leaderboard.
- Active members may read active or archived room leaderboards.
- Soft-deleted room leaderboards are visible only to platform administrators.
- Former members do not appear.
- All active members appear, including members with zero eligible study time.
- Only the latest membership cycle counts. A rejoin replaces the previous join
  boundary, and contributions before that latest join are excluded.
- Room creation is also the owner's initial join at the room creation time.

Membership and room lifecycle handlers compare `(occurred_at, event_id)` before
updating their current projection. Late delivery therefore cannot replace newer
state. Projections are eventually consistent and every handler uses a durable
Ranking-owned receipt in the same transaction as its changes.

## Overall Study-Time Rules

Only completed Study sessions with both start and completion timestamps contribute.
Legacy completion facts without `started_at` are acknowledged and ignored. Study
time is uncapped. A contribution is the exact overlap of the half-open session
interval with the selected period, the calculation time, and the member's latest
join boundary. Overlaps are summed before the result is truncated to whole seconds.

Equal scores use competition ranking (`1, 2, 2, 4`). Rows are ordered by score
descending and then user ID ascending.

## Calendar Periods

All tabs describe the current Solar Hijri period in `Asia/Tehran`:

- `WEEKLY`: Saturday 00:00 through the following Saturday 00:00.
- `MONTHLY`: the first instant of the current Persian month through the first
  instant of the next Persian month.
- `YEARLY`: Farvardin 1 through the following Farvardin 1.

Local boundaries are converted to UTC instants for persistence queries. Active
sessions do not contribute until their completion event is consumed.

## Incoming Events

Ranking consumes `StudyRoomCreated`, `StudyRoomArchived`,
`StudyRoomSoftDeleted`, `UserJoinedStudyRoom`, `UserLeftStudyRoom`, and
`StudySessionCompleted`. Consumers tolerate duplicate and out-of-order delivery.
Ranking starts from events prepared after its deployment; V1 has no historical
backfill and assumes there are no pre-existing rooms at launch.

## Error Contract

Ranking follows Identity's reference error convention. Domain failures inherit
`DomainError`; use-case failures inherit `RankingApplicationError`, whose only
shared behavior comes from `MessageError`, never `DomainError`. Every concrete error
defines a stable, human-readable default message, while entrypoints own transport
mapping.

## API

`GET /v1/ranking/rooms/{room_id}/leaderboards/overall-study-time` accepts the
period, an opaque cursor, and a bounded page size. It returns period boundaries,
calculation time, score unit, ranked user rows, and the next cursor.

## Persistence and Concurrency

PostgreSQL is authoritative. Ranking tables have no foreign keys into another
bounded context. Unique constraints protect leaderboard kinds, session
contributions, and event receipts. Conditional upserts protect current projections;
immutable contribution inserts protect duplicate Study-session facts.
