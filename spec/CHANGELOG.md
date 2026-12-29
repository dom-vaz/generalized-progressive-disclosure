# Changelog — the manifest

All notable changes to `manifest.md` and `schemas/`. The format follows Keep a Changelog.
Versions follow semantic versioning; before 1.0.0 any version may break. From 1.0.0,
[M10.1] applies.

## [1.0.0] — 2026-12-13

First stable release (**Generalized Progressive Disclosure**).

- Title updated to *Generalized Progressive Disclosure — The Manifest*.
- Standardized US English spelling across `spec/` (`behavior`, `Licenses`).
- [M8.2]: conformance level **core** declared for version `1.*`.
- Aligned all normative JSON Schema `$id` and `$ref` URIs and conformance suite metadata to `1.0.0`.
- Verified across 42 conformance cases, 95 covered normative statements, sync and async Python reference surfaces, and four distinct domains on an unchanged core.

## [0.3.1] — 2026-09-30

Informative only. No normative statement changes.

- Annex A.2: a Selector that ranks can put the rank into the scent of each hit, because the
  Frontier is a set. Found during retrieval-domain validation. (F-13)

## [0.3.0] — 2026-09-30

Two findings from the Python reference implementation.

- M5.3: the State is rebuilt from the first Material, the limits, and the Event Log. The
  claim that `material_extended` and `demand_accepted` alone are enough was false for a
  `search` with `disclose = true` that discloses a hit that already exists. (F-11)
- M6.10: each unit of an extension of *u* must refine *u*. The conformance checker and the
  reference implementation already required this; the manifest did not say it. (F-12)

## [0.2.0] — 2026-09-30

Four findings from writing the conformance suite. Identifiers are kept; one is added.

- M4.3, M4.5: a failed `open` returns a reason code: `invalid-material`,
  `extension-failed`, or `extension-invalid`. (F-1)
- M6.10: "at most once for each unit" contradicted atomic rejection. The core never calls
  `extend` again for a unit whose extension it committed; after a failed or invalid request
  the unit stays `pending`, and a later demand may request it again. (F-2)
- M4.29 (new, [Section 4.5](manifest.md#45-the-order-of-rejection-reasons)): the order in which rejection reasons are checked, so that [M9.1] can
  hold. (F-3)
- M4.22, M4.23: `search` with `disclose = true` now applies the full disclose of M4.13 and
  M4.14 to the available hits, including extensions of `pending` hits.
  Before, a `pending` hit was disclosed without extension, which broke frontier
  completeness. (F-4)

- M3.2, M3.9: the strata are ordered by "is finer than", so a "minimal" stratum was the
  finest, the opposite of what was meant. Now "coarsest". (F-5)
- M4.27: an episode that opened with only a search target had nothing available, and so
  was `exhausted` at `open` before the host could search. `exhausted` now also needs that no
  search target is disclosed. (F-6)

- M3.14: the finer end of each new edge must be a new unit. Before, an extension could give
  a unit that exists a new unit that it refines, which breaks the down-set rule of
  `disclosed`. (F-7)
- M4.21: when a search drops a hit that is already in the Material, it also drops the edges
  of that hit. (F-8)

- M3.22 withdrawn; M3.23, M4.17, M4.18 changed. For a unit with two parents, the rule of
  availability (one parent disclosed) and the down-set rules (every parent disclosed)
  conflicted. `disclosed` is now **connected**: each disclosed non-root unit covers a
  disclosed unit. The cascade of a withdraw follows chains: it takes the units that lose
  their last chain to a root. (F-9)
- M8.4: a harness over a pipe cannot see API names. The suite checks that the mapping is
  complete and one-to-one; that it matches the API is declared, not checked. (F-10)

## [0.1.0] — 2026-09-20

First draft of the normative manifest and schemas.

- 101 normative statements, M1.1 to M10.4. [Section 3](manifest.md#3-data-model) was renumbered in sequence before release,
  after M3.16 (a Material is a value) and M3.23 (`disclosed` is a down-set) were added.
  M4.17 and M4.18 changed from no-cascade to cascade before release. M3.21 records the
  disclosure order that the cascade uses.
- Four schemas: material, demand, event, declaration.
- One conformance level, core.
- BCP 14 keywords, with a declared exception to ASD-STE100 for SHOULD. No SHOULD used.
