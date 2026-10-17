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

Every projected Study room has enabled `OVERALL_STUDY_TIME` and
`PROGRESSION` leaderboards. A leaderboard definition is separate from its metric
contribution data so later leaderboard kinds can reuse room access, membership
projection, weekly-window calculation, pagination, and delivery idempotency while
owning metric-specific policies and tables.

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
- Room creators/owners (typically counselors or platform administrators) cannot start
  study sessions and are not enrolled in `ranking_room_members`. Only students who join
  via `UserJoinedStudyRoom` (including student room administrators) are enrolled as
  ranked members.
- When an unranked user (such as the room owner) or an anonymous caller queries leaderboard
  endpoints, `current_user_context` is `None`, and `/progression/me` returns `is_eligible: false`.

Membership and room lifecycle handlers compare `(occurred_at, event_id)` before
updating their current projection. Late delivery therefore cannot replace newer
state. Projections are eventually consistent and every handler uses a durable
Ranking-owned receipt in the same transaction as its changes.

## Overall Study-Time Rules

Only completed Study sessions with both start and completion timestamps contribute.
Legacy completion facts without `started_at` are acknowledged and ignored. Study
time is uncapped. A contribution is the exact overlap of the half-open session
interval with the current week, the calculation time, and the member's latest
join boundary. Overlaps are summed before the result is truncated to whole seconds.

Equal scores use competition ranking (`1, 2, 2, 4`). Rows are ordered by score
descending and then user ID ascending.

## Consistency Tracking

Ranking consumes Gamification's public `StreakAdvanced` fact and stores one
immutable contribution per user and Tehran activity date. Consistency activity
is tracked as an input to the Progression Leaderboard and `/progression/me`.
A consistency score is the number of distinct advanced dates inside the window,
no later than the calculation date, and on or after the Tehran calendar date of
the member's latest join. An advancement on the join date counts regardless of
join time.

The event's cumulative `streak_days` value is retained for audit but does not
replace the window score. Recovery restoration, frozen days, and planned rests do
not contribute unless Gamification emits `StreakAdvanced` for a date.

## Progression Rules

Progression compares the current partial week with the equivalent portion of the
previous week. Study time uses the exact corresponding Tehran weekday and local
time. Consistency uses all distinct activity dates through the corresponding
Tehran weekday because its source fact has date granularity.

Each metric uses bounded symmetric progression:

```text
metric_progress = 100 * (current - previous) / max(current, previous)
```

Both-zero values produce zero. Zero-to-positive produces `+100`, and
positive-to-zero produces `-100`. The final score is 70% study-time progression
and 30% consistency progression, rounded to a whole percent with halves away from
zero. Scores therefore remain between `-100` and `+100`.

A member is eligible when at least one enabled metric has a nonzero value in the
previous comparison window. The latest membership-cycle boundary applies to both
windows, so a new or recently rejoined member without an eligible baseline does
not appear and receives no current-user context. Progression weights are fixed
in domain policy at 70% (7,000 basis points) study-time progression and 30%
(3,000 basis points) consistency progression.

## Weekly Window

All leaderboards describe the current week in `Asia/Tehran`, from Saturday 00:00
through the following Saturday 00:00. Leaderboard periods are not selectable.
Local boundaries are converted to UTC instants for persistence queries. Active
sessions do not contribute until their completion event is consumed.

Every response also includes the immediately preceding week's top three current
members. The podium uses the current active-membership projection and latest join
boundary, excludes members whose score for that week is zero, returns at most
three deterministically ordered rows even at a tie, and retains competition rank
values. Former members are not historical winners.

For progression, the previous-week podium compares the equivalent partial span of
the previous week with the same span two weeks ago. It includes only eligible
members with a positive progression score and may contain fewer than three rows.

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

`GET /v1/ranking/rooms/{room_id}/leaderboards/overall-study-time`,
`GET /v1/ranking/rooms/{room_id}/leaderboards/consistency`, and
`GET /v1/ranking/rooms/{room_id}/leaderboards/progression` accept a bounded page
size. The limit returns the first N deterministically ordered
users. When the authenticated user is outside that set, the response also
returns their current entry and the immediately adjacent entries above and
below them. Both return Tehran-offset current and previous week boundaries,
calculation time, score unit, generic ranked `(rank, user_id, score)` rows, and
the previous week's podium. The response does not repeat the leaderboard kind,
which is implied by the endpoint. Any legacy `period` query parameter is rejected
as invalid input.

`GET /v1/ranking/rooms/{room_id}/leaderboards/progression/me` provides the
authenticated member's comparison breakdown between the current week and the
equivalent partial span of the previous week. When the caller is an active room
member with an eligible previous-window baseline, it returns their current and
previous study time (seconds), current and previous consistent days, overall
progression score, calculation timestamp, and week start timestamps. If the caller
is not an active room member or lacks an eligible baseline, it returns `is_eligible: false`
without extra metrics. An unauthenticated request is rejected with 401.

## Persistence and Concurrency

PostgreSQL is authoritative. Ranking tables have no foreign keys into another
bounded context. Unique constraints protect leaderboard kinds, session
contributions, and event receipts. Conditional upserts protect current projections;
immutable contribution inserts protect duplicate Study-session and streak facts.
Progression scores are derived at query time; they are not persisted or copied into
a separate contribution table.
