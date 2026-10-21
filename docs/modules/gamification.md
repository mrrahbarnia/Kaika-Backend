# Gamification Bounded Context

## Status

Approved MVP domain specification for Gamification.

## Responsibility and Boundary

Gamification owns user XP, user levels, daily consistency streaks, frozen days,
planned rests, streak recovery challenges, activated-referral projections,
achievements, and their histories. It
stores foreign user and Study session identifiers but never reads or mutates
Identity or Study tables. It consumes public events through the Events Outbox and
publishes its own past-tense facts in the same transaction as state changes.

## Roles and Progression

Gamification defines two user groups with distinct progression and mechanics:
1. **Student** (`USER` platform role in Identity / token payload)
2. **Counselor** (`COUNSELOR` or `ADMIN` platform role in Identity / token payload)

### Level Progression

- Cumulative public XP thresholds for **Student**: level 1 at 0, level 2 at 50, level 3 at 100, level 4 at 300, and level 5 at 600.
- Cumulative public XP thresholds for **Counselor**: level 1 at 0, level 2 at 25, level 3 at 50, level 4 at 150, and level 5 at 300.
- Levels never decrease and have no rewards in MVP.
- Counselors gain XP exclusively through achievements (`REFERRALS` and `STUDENTS`). Study sessions do not grant XP or advance streaks for counselors.
- Daily consistency streaks, frozen days, planned rests, and streak recovery challenges are exclusive to students. For counselors, streak and frozen counters remain 0, and rest/recovery endpoints reject requests.

## MVP Progression

- `Asia/Tehran` defines Gregorian streak dates, frozen-day month boundaries, and
  planned-rest dates. Persisted timestamps and duration-based deadlines remain
  timezone-aware UTC.
- Every ended Study session by a student is evaluated for XP independently of streak and
  recovery rules. It grants one half-XP unit per completed minute, capped at 240
  eligible minutes per session. Half units accumulate exactly; the public XP value
  and level calculation round a remaining half upward. The 20-minute daily streak
  threshold is never an XP eligibility threshold.
- Study qualifies a Tehran calendar date for streak purposes after 20 cumulative
  minutes across all Study sessions assigned to that date. Session time spanning
  Tehran midnight is split across the Tehran dates actually studied. Reaching the
  threshold normally advances the streak immediately during event handling, and a
  date advances a streak at most once.
- Streak qualification is source-extensible. Each activity source owns an
  independent Gamification policy and projection, and satisfying any one source
  qualifies the date once. Sources do not share equivalent minutes or other common
  progress units. Adding a source requires a producer-specific event handler and
  policy, then delegates the qualified date to the shared streak reconciliation
  use case. A new source does not grant Study XP or count toward Study-session
  recovery unless its approved requirements say so explicitly.
- Consistency achievements are earned once: I at 7 days grants 100 XP, II at 30
  days grants 200 XP, and III at 100 days grants 300 XP plus one frozen day.
  Achievement XP can cause level advancement. Frozen rewards obey the configured
  capacity.

## Frozen Days and Daily Finalization

New profiles begin with the configured maximum frozen balance. On each Gregorian
month boundary in Tehran every profile is refilled directly to that maximum. A
missed ordinary day automatically consumes one frozen day and leaves the streak
unchanged. With no frozen day, a positive streak becomes zero and its former value
is preserved in a recovery offer. A zero streak simply remains zero.

Producer business timestamps, including Study session `started_at` and
`completed_at`, determine activity duration and Tehran dates; event processing time
is retained only for delivery and idempotency records. A qualified date advances
immediately only when every preceding date has already been reconciled. An
out-of-order qualified date remains pending and is applied after its earlier dates
are resolved.

Days are finalized 15 minutes after Tehran midnight. Events delivered after a date
has been finalized still grant XP, but never rewrite streak, frozen-day,
achievement, rest, or recovery history. Catch-up processing is chronological; it
finalizes the preceding month's last date before applying the new month's refill.
Maintenance runs once per Tehran day at the configured minute after midnight and
also catches up all outstanding dates when the scheduler process starts. It is a
clock trigger for missed dates, frozen consumption, refill, recovery expiry, and
catch-up; event handling and maintenance both use the same Gamification-owned
streak-day reconciliation rules.

## Planned Rest

A user with a positive streak and no open recovery or other open rest may book one
immutable rest of 1 through 7 inclusive Tehran dates. Its start must be at least 24
hours in the future and at least 90 days after the previous rest start. Rest cannot
be cancelled. During its dates, study grants XP but the streak and consistency
achievement do not advance and frozen days are not consumed.

## Streak Recovery

An unprotected break offers the static `three_two_hour_sessions` challenge. The
user must accept within 72 hours. Once accepted, three distinct Study sessions of
at least 120 minutes each must complete within seven days. Only sessions completed
after acceptance and no later than the deadline count.

Recovery progress is independent of the daily 20-minute Study streak threshold.
Only a distinct Study session of at least 120 minutes that completes within the
accepted challenge window counts, regardless of other Study time accumulated on
that date. Every such session still receives its ordinary capped Study XP.

While an offer or accepted challenge is open, study grants XP and may advance
challenge progress but cannot advance the streak or consume frozen days. A date
that otherwise qualifies is resolved as paused and is never added retroactively.
Success restores exactly the pre-break streak. Expiry permanently loses it; the
next qualifying day begins at one.

## Achievement Definitions and Referrals

Achievement families and their progress semantics are code-defined. PostgreSQL
stores the enabled levels for each family, including required progress and XP or
frozen-day rewards. FastAPI startup inserts any missing initial definitions before
serving requests and preserves existing rows, including changed or disabled values.
Changes to existing definitions remain controlled database operations. Redis is not
used for achievement configuration.

`CONSISTENCY` measures streak days (Student-only). `REFERRALS` measures the number of distinct
invited accounts that completed activation (Students and Counselors). Initial referral levels are one, five,
and ten activated invites, granting 50, 150, and 300 XP respectively. `STUDENTS` measures the cumulative
number of distinct accepted students (Counselor-only). Initial student levels are one, five, and ten
accepted students, granting 50, 150, and 300 XP respectively. Disabled levels are not newly earned,
while already-earned achievements remain part of the user's history.

Gamification consumes the inviter and invitee identifiers from Identity's
`InvitedUserActivated` fact. It stores an immutable projection unique by invitee,
increments the inviter's profile under lock, and evaluates referral definitions in
the same transaction. Delivery and semantic duplicates are no-ops.

For counselors, Gamification consumes counselor and student identifiers from CounselorRelations'
`StudentInvitationAccepted` fact. It stores an immutable projection unique by (counselor, student),
increments the counselor's assigned student count under lock, and evaluates student achievement definitions
in the same transaction.

## Incoming and Outgoing Events

Gamification consumes `UserActivated` (with user role), `InvitedUserActivated`,
`StudentInvitationAccepted`, and `StudySessionCompleted`. Handlers own their PostgreSQL transactions
and use a durable event receipt in the same transaction as all resulting changes.

Public facts include `XPGranted`, `UserLeveledUp`, `StreakAdvanced`,
`FrozenDayConsumed`, `FrozenDaysRefilled`, `PlannedRestScheduled`,
`StreakRecoveryOffered`, `StreakRecoveryAccepted`, `StreakRecovered`,
`StreakRecoveryExpired`, and `AchievementEarned`.

## Error Contract

Gamification follows Identity's reference error convention. Its domain error family
inherits `DomainError` and every concrete error defines a stable, human-readable
default message. If Gamification introduces use-case failures, they must inherit a
module-owned `GamificationApplicationError` based on `MessageError`, never
`DomainError`; entrypoints own transport mapping.

## API

Authenticated users may read their profile, book a planned rest, and accept their
offered recovery challenge. The profile returns rounded XP, current and next level,
streak and frozen balance (0 for counselors), open rest and recovery state (null for counselors), and for every achievement
family applicable to the user's role its current progress, highest earned level, and exactly the next enabled
locked level. Planned-rest `start_date` and `end_date` are Gregorian calendar dates
interpreted in `Asia/Tehran`; recovery deadline timestamps are timezone-aware UTC.
Authenticated users may also retrieve their rounded current XP, current level,
next level, and the cumulative XP required for the next level from
`GET /v1/gamification/me/xp`. The next level and next-level requirement are null
when the user has reached the highest defined level.

HTTP reads are handled by `GamificationQueryService` in `application/queries.py`.
State-changing use cases, event consumers, and maintenance remain in
`GamificationService` in `application/services.py`.

## Concurrency and Persistence

PostgreSQL is authoritative. Profile mutations lock the owning profile row.
`activity_date`, `last_finalized_date`, and planned-rest dates represent Gregorian
calendar dates in `Asia/Tehran`; timestamp columns remain timezone-aware UTC.
`last_reconciled_date` tracks the latest chronologically resolved streak date and
may be ahead of `last_finalized_date` when current qualifying activity advances
immediately. A durable daily decision records pending qualification, advancement,
pause, frozen protection, break, or inactivity. Unique constraints protect incoming
event receipts, semantic Study-session processing, one daily streak decision, XP
sources, achievement levels, recovery session progress, and open rest/recovery
records. Repositories use explicit statements rather than ORM identity-map
mutation. Event-driven reconciliation and time-based maintenance are idempotent and
safe to run more than once.
