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

Every projected Study room has enabled `OVERALL_STUDY_TIME` and `CONSISTENCY`
leaderboards. A leaderboard definition is separate from its metric contribution
data so later progression and contribution leaderboards can reuse room access,
membership projection, period calculation, pagination, and delivery idempotency
while owning metric-specific policies and tables.

The V1 leaderboard returns user identifiers only. It must not query Identity or
copy names from Identity without a separately approved public event contract.

## Membership and Access

- Active and archived room leaderboards are publicly readable. A valid optional
  Identity token adds the caller's current ranking context when applicable.
- Soft-deleted room leaderboards are visible only to platform administrators.
- Former members do not appear, and anonymous callers receive no current-user
  context.
- All active members appear, including members with a zero score.
- Only the latest membership cycle counts across every leaderboard. Leaving removes
  the user from all rankings. A rejoin replaces the previous join boundary, resets
  every score to zero, and excludes contributions before that latest join.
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

## Consistency Rules

Ranking consumes Gamification's public `StreakAdvanced` fact and stores one
immutable contribution per user and Tehran activity date. A consistency score is
the number of distinct advanced dates inside the selected period, no later than
the calculation date, and on or after the Tehran calendar date of the member's
latest join. An advancement on the join date counts regardless of join time.

The event's cumulative `streak_days` value is retained for audit but does not
replace the period score. Recovery restoration, frozen days, and planned rests do
not contribute unless Gamification emits `StreakAdvanced` for a date.

## Calendar Periods

All tabs describe the current Solar Hijri period in `Asia/Tehran`:

- `WEEKLY`: Saturday 00:00 through the following Saturday 00:00.
- `MONTHLY`: the first instant of the current Persian month through the first
  instant of the next Persian month.
Local boundaries are converted to UTC instants for persistence queries. Active
sessions do not contribute until their completion event is consumed.

Every response also includes the immediately preceding period's top three current
members. The podium uses the current active-membership projection and latest join
boundary, excludes members whose score for that period is zero, returns at most
three deterministically ordered rows even at a tie, and retains competition rank
values. Former members are not historical winners.

## Incoming Events

Ranking consumes `StudyRoomCreated`, `StudyRoomArchived`,
`StudyRoomSoftDeleted`, `UserJoinedStudyRoom`, `UserLeftStudyRoom`, and
`UserRemovedFromStudyRoom`, `StudySessionCompleted`, and Gamification's
`StreakAdvanced`. Consumers tolerate duplicate and out-of-order delivery. Ranking
starts from events prepared after its deployment; V1 has no historical backfill
and assumes there are no pre-existing rooms at launch.

## Error Contract

Ranking follows Identity's reference error convention. Domain failures inherit
`DomainError`; use-case failures inherit `RankingApplicationError`, whose only
shared behavior comes from `MessageError`, never `DomainError`. Every concrete error
defines a stable, human-readable default message, while entrypoints own transport
mapping.

## API

`GET /v1/ranking/rooms/{room_id}/leaderboards/overall-study-time` and
`GET /v1/ranking/rooms/{room_id}/leaderboards/consistency` accept the period and
a bounded page size. The limit returns the first N deterministically ordered
users. When the authenticated user is outside that set, the response also
returns their current entry and the immediately adjacent entries above and
below them. Both return Tehran-offset current and previous period boundaries,
calculation time, score unit, generic ranked `(rank, user_id, score)` rows, and
the previous period's podium. The response does not repeat the leaderboard kind
or period, which are implied by the endpoint and request.

## Persistence and Concurrency

PostgreSQL is authoritative. Ranking tables have no foreign keys into another
bounded context. Unique constraints protect leaderboard kinds, session
contributions, and event receipts. Conditional upserts protect current projections;
immutable contribution inserts protect duplicate Study-session and streak facts.
