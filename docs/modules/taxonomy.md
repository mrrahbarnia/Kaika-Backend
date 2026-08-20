# Taxonomy Bounded Context

## Status

Approved domain specification for the Taxonomy bounded context.

## Responsibility

Taxonomy owns the hierarchical category catalog used for discovery metadata. A
category has a stable identifier, display name, immutable optional parent, lifecycle
status, and timestamps. Categories may be nested to arbitrary depth.

Taxonomy does not own Study rooms, learning subjects, XP classification, missions,
or any consumer's category associations. Consumers store category identifiers and
must not query Taxonomy tables or import its domain or persistence models.

## Hierarchy and Naming

- A category is either a root or the direct child of one active category.
- Parent assignment is immutable after creation. Reparenting is not part of MVP.
- Names are trimmed, non-empty, at most 255 characters, and compared using Unicode
  case-folding.
- Normalized names are unique among siblings. Root categories share one root
  namespace. The same name may appear in different branches.
- Archived names remain reserved.

## Lifecycle

- Categories are `ACTIVE` or `ARCHIVED`.
- Archival is terminal and always soft; restore and hard deletion are not MVP actions.
- Archiving a category archives its complete descendant subtree atomically.
- An archived category cannot accept new children and is excluded from public reads
  and active-category validation.
- Existing consumer references are historical metadata and are not rewritten when a
  category is archived.

## Domain Events

Taxonomy emits schema-version-1 `CategoryCreated`, `CategoryRenamed`, and
`CategoryArchived` facts. Aggregate changes and Outbox rows commit in one transaction.

## Public Application Contract

`CategoryLookup` is the read-only cross-context contract. It accepts UUID values and
returns the subset that currently identifies active categories. It exposes no
Taxonomy aggregate, repository, ORM mapping, or database session.

Study has explicit approval to call this contract synchronously before creating a
room. Validation is authoritative at lookup time. Later archival does not invalidate
an existing Study room or remove its stored category identifiers.

Consumers must not add foreign keys to `taxonomy_categories`, even when they share
the PostgreSQL database. When a consumer requires authoritative category existence
or lifecycle validation, it calls this producer-owned application contract and keeps
its own opaque identifier reference.

## Error Contract

Taxonomy follows Identity's reference error convention. Domain failures inherit
`DomainError`; use-case failures inherit `TaxonomyApplicationError`, whose only
shared behavior comes from `MessageError`, never `DomainError`. Every concrete error
defines a stable, human-readable default message, while entrypoints own transport
mapping.

## Redis Read Cache

Taxonomy caches active detail reads, root/direct-child pages, and batched active-ID
lookups under the `taxonomy:categories:` namespace for five minutes by default.
PostgreSQL remains authoritative. Redis failures and corrupt payloads are treated as
cache misses and never reject reads or committed commands.
The TTL is configured with `TAXONOMY__CACHE_TTL_SECONDS` and defaults to `300`.

Every cache key includes a random generation token. Successful category commands
replace the token after the PostgreSQL transaction commits, and Taxonomy's Outbox
handlers repeat the invalidation as a retryable fallback. Cache writes compare their
captured generation atomically before storing, so a read racing with a command cannot
repopulate the invalidated generation. Old generations expire naturally; no key scan
is used.

## HTTP Access

Active category reads are public. Creating, renaming, and archiving categories
requires an Identity-authenticated platform administrator. Identity tokens are
translated to a Taxonomy-owned actor record at the HTTP boundary.
