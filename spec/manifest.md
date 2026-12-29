# Generalized Progressive Disclosure — The Manifest

**Version:** 1.0.0 · **Date:** 2026-12-13 · **Accepted:** 2026-12-13 · **License:** Apache-2.0

> **Language.** This document uses ASD-STE100 Simplified Technical English, Issue 8, with
> one declared exception: the conformance keywords of [Section 1.2](#12-conformance-keywords) (BCP 14), which include SHOULD
> and SHOULD NOT. All changes to this document must keep both.

## How to read this document

- A statement with an identifier in the form **[M*n*.*m*]** is **normative**.
- A paragraph marked *Note* is **informative**. It explains; it does not bind.
- The JSON schemas in `schemas/` are normative for the shape of data. Where a schema and
  the prose disagree, the prose is correct and the schema has a defect.
- Terms in **bold** at first use are defined in [Section 2](#2-definitions).

---

## 1. Scope and conventions

**[M1.1]** This document specifies the behavior of a **progressive disclosure engine** (the
**engine**) and the contracts of its **plug-ins**. An implementation conforms to this
document when it satisfies [Section 8](#8-conformance).

**[M1.2]** This document does not specify any of these: a user interface; a storage
format; a network transport; a display; a summarizer; a tokenizer; a method to rank
material by relevance. An implementation MAY provide each of them outside the engine.

**[M1.3]** This document does not depend on a programming language. It describes states,
transitions, and data. It does not describe a style of call. An implementation MAY expose
a synchronous surface, an asynchronous surface, or both.

*Note.* The Model Context Protocol community (`progressive-disclosure-wg`) also uses the
term "progressive disclosure", for deferred discovery and grouping of primitives. The Agent
Skills specification (`agentskills.io`) uses it for a three-level file layout. This
document is independent of both. It specifies a general engine over opaque material. Those
patterns are instances of it.

### 1.2 Conformance keywords

**[M1.4]** The key words MUST, MUST NOT, REQUIRED, SHALL, SHALL NOT, SHOULD, SHOULD NOT,
RECOMMENDED, MAY, and OPTIONAL in this document are to be interpreted as described in
BCP 14 (RFC 2119, RFC 8174) when, and only when, they appear in all capitals.

**[M1.5]** This document uses SHALL and SHALL NOT nowhere. It uses SHOULD and SHOULD NOT
only in the statements that Annex A.1 lists.

### 1.3 Identifiers and citation

**[M1.6]** Each normative statement has a stable identifier. An identifier is never reused
for a different statement. A statement that is withdrawn keeps its identifier, with the
text "withdrawn" and the version that withdrew it.

## 2. Definitions

### 2.1 Normative names

**[M2.1]** The names in this table are **normative names**. For each one, an
implementation MUST do one of two things. It MUST use the normative name in its public API,
with the casing convention of its language. Or it MUST give a **name mapping** ([Section 8.3](#83-the-conformance-declaration)) from
the normative name to its local name.

| Normative name | Meaning |
|---|---|
| **Unit** | The smallest addressable item of material. It has an opaque payload, a cost, one stratum, and a scent. |
| **Stratum** | A level of resolution. Strata have a partial order from coarse to fine. |
| **Material** | The set of units of one episode, with the relation *refines*. |
| **refines** | The relation between units. Unit *u* refines unit *v* when *u* gives finer detail of what *v* gives. |
| **Budget** | A measure that disclosure uses up, with a limit and a form of scarcity. |
| **Demand** | A request from the host to disclose, withdraw, search, or close. |
| **State** | The disclosure state of an episode: the units disclosed and the units withdrawn. |
| **Episode** | One run, from `open` to a stop status, over one material. |
| **Frontier** | The view of the units that are available from a state, with their scents and costs, and the search targets. |
| **Selector** | The seam that answers a `search` demand. |

### 2.2 Defined terms

| Term | Meaning |
|---|---|
| **host** | The program that uses the engine. It makes demands, shows material, and saves state. |
| **core** | The part of the engine that this document specifies fully. It is the same in every domain. |
| **seam** | An interface that this document defines and a plug-in implements. |
| **plug-in** | A component that the host supplies to implement one seam. |
| **root** | A unit that refines no unit. |
| **covers**, **covering relation** | *u* covers *v* when *u* refines *v* and no unit is between them. "The covers of *v*" are the units that cover *v*. |
| **down-set** | A set of units closed under "is refined by". |
| **available** | A unit that the Frontier offers for a `disclose` ([Section 3.8](#38-frontier)). |
| **search target** | A disclosed unit with `covers = unbounded`. |
| **hit** | A unit that a `search` demand added. |
| **extension** | An addition of units and edges to the material during an episode. |
| **frontier completeness** | The rule that every cover of a disclosed unit is in the material ([Section 3.3](#33-material-and-refines)). |
| **wall**, **gradient** | The two forms of a budget ([Section 3.4](#34-budget)). |
| **spent**, **limit**, **headroom** | Fields of a budget. `headroom = limit − spent`. |
| **obligation** | A rule that a plug-in MUST keep and the core cannot check ([Section 7](#7-obligations)). |
| **oracle** | A function that a plug-in author supplies to complete a test template ([Section 7](#7-obligations)). |
| **Event Log** | The ordered events of an episode ([Section 5](#5-events)). |

## 3. Data model

### 3.1 Strata

**[M3.1]** A Material declares a finite set of strata and a partial order on them, "is
finer than". The order MUST be reflexive, antisymmetric, and transitive. It need not be
total.

**[M3.2]** The set of strata MUST have at least one **coarsest** stratum: a stratum than
which no stratum is coarser.

### 3.2 Unit

**[M3.3]** A Unit has these fields:

| Field | Type | Rule |
|---|---|---|
| `id` | value | Unique within the Material. Comparable for equality. Serializable. The type is not specified. |
| `stratum` | stratum | Exactly one. |
| `scent` | opaque | The unit's own short description. The core MUST NOT read it. |
| `cost` | map from budget id to (estimate, tolerance) | One entry for each declared budget. `estimate ≥ 0`, `tolerance ≥ 0`, in the budget's measure. |
| `covers` | `complete`, `pending`, or `unbounded` | [Section 3.3](#33-material-and-refines). |
| payload | opaque | Not stored in the core. Obtained through the Payload Source ([Section 6.4](#64-payload-source)). The core MUST NOT read it. |

**[M3.4]** The core MUST treat `scent` and the payload as opaque. It MUST NOT make a
decision that depends on their content.

### 3.3 Material and *refines*

**[M3.5]** A Material is a finite set of Units and a relation *refines* on them. The set
MAY grow during an episode ([Section 3.3.1](#331-extensions)). It MUST NOT shrink.

**[M3.6]** *refines* MUST be a strict partial order: irreflexive, transitive, acyclic.

**[M3.7]** If *u* refines *v*, the stratum of *u* MUST be strictly finer than the stratum
of *v*.

**[M3.8]** A unit MAY refine more than one unit.

**[M3.9]** A Material MUST have at least one root. Each root MUST sit at a coarsest
stratum.

**[M3.10]** The field `covers` answers one question: are all the covers of this unit in the
Material?

| Value | Meaning |
|---|---|
| `complete` | All covers are present. A leaf MUST be `complete`. |
| `pending` | Not yet. One extension ([Section 6.2](#62-material-provider)) supplies them all. |
| `unbounded` | Never all present. Covers arrive only through `search` demands ([Section 4.2.3](#423-search)). |

**[M3.11]** **Frontier completeness.** Take each unit in `disclosed` whose `covers` is not
`unbounded`. Every unit that covers it MUST be in the Material before the core builds the
Frontier. The core cannot check this rule. It is obligation O-4 ([Section 7](#7-obligations)).

#### 3.3.1 Extensions

**[M3.12]** An extension adds units and edges. It MUST NOT remove a unit or an edge.

**[M3.13]** An extension MUST NOT change the `id`, `stratum`, `scent`, or `cost` of a unit
that exists. It MUST NOT change an edge between units that exist. It MAY set `covers` of
the unit that it extends from `pending` to `complete`. It MUST change nothing else on a
unit that exists.

**[M3.14]** An extension MUST NOT add a root. Each new unit MUST refine a unit that exists.
The finer end of each new edge MUST be a new unit, so that no unit that exists gains a unit
that it refines.

**[M3.15]** After an extension, [M3.6], [M3.7], and the uniqueness of `id` MUST still hold.

#### 3.3.2 A Material is a value

**[M3.16]** The Material that a host gives to `open` is a value. From `open` on, the Episode
holds its own Material. Growth in one Episode MUST NOT change the Material given to `open`,
and MUST NOT change the Material of another Episode. A host MAY give the same Material to
many `open` calls.

### 3.4 Budget

**[M3.17]** An Episode has one or more Budgets. Each Budget has:

| Field | Owner | Rule |
|---|---|---|
| `id` | plug-in | Unique within the Episode. |
| `measure` | plug-in | A type with a total order, an addition, a zero, and no negative value. |
| `form` | plug-in | `wall` or `gradient`. |
| `limit` | host | A quantity in `measure`. |
| `spent` | core | The sum of `cost.estimate` over the units in `disclosed`, and no others. |

**[M3.18]** A `wall` is a limit that a `disclose` MUST NOT pass. A `gradient` is a limit
that a `disclose` MAY pass; the core records that `spent` passed it ([Section 5](#5-events)).

### 3.5 Demand

**[M3.19]** A Demand has a `kind` and the fields of that kind:

| `kind` | Fields | Meaning |
|---|---|---|
| `disclose` | `units`: a list of ids | Add the units to `disclosed`. |
| `withdraw` | `units`: a list of ids | Move the units from `disclosed` to `withdrawn`. |
| `search` | `target`: one id; `query`: opaque; `count`: integer ≥ 0; `disclose`: boolean | Ask the Selector for up to `count` covers of `target` that match `query`. Add the hits to the Material. With `disclose = true`, also disclose them. |
| `close` | none | End the episode with status `satisfied`. |

**[M3.20]** The core MUST NOT read `query`. It MUST pass it to the Selector unchanged.

### 3.6 State

**[M3.21]** A State has two sets of units, `disclosed` and `withdrawn`. They MUST be
disjoint. The State MUST also record the order in which the units of `disclosed` entered
it. A unit that is disclosed again after a withdrawal takes the last position. The Event
Log fixes this order: it is the order of the `episode_opened` roots and the
`unit_disclosed` events.

**[M3.22]** Withdrawn in 0.2.0. It said that the union of `disclosed` and `withdrawn` is a
down-set of *refines*. For a unit with two parents, that conflicts with [M3.28].

**[M3.23]** `disclosed` MUST be **connected**: each unit in `disclosed` that is not a root
MUST cover at least one unit in `disclosed`. So each disclosed unit has a chain of
disclosed units, each one covering the next, up to a root. A unit with two parents needs
only one of them disclosed.

**[M3.24]** Every root MUST be in `disclosed`.

**[M3.25]** For each Budget, `spent` MUST equal the sum of `cost.estimate` over
`disclosed`.

### 3.7 Episode

**[M3.26]** An Episode has these parts:

- one Material;
- one or more Budgets;
- one State;
- `demands`, the ordered list of accepted demands;
- `status`, one of `open`, `satisfied`, `exhausted`, `complete`.

**[M3.27]** All state of the engine between two demands MUST live in the Episode. The core
MUST NOT hold state outside it. A plug-in MAY hold its own state; that state is outside
this specification.

### 3.8 Frontier

**[M3.28]** A unit is **available** when all three conditions hold:

1. it is not in `disclosed`;
2. at least one unit that it covers is in `disclosed`;
3. it is not a root.

**[M3.29]** The Frontier of an Episode consists of three parts:

- for each available unit: its `id`, `scent`, `stratum`, and `cost` for each budget;
- for each search target: its `id` and `scent`;
- for each Budget: `spent`, `limit`, `form`, and `headroom`.

**[M3.30]** The Frontier is a set. Its order is not specified. The core MUST derive it from
the State and the Material; it MUST NOT be stored state.

## 4. Operations

**[M4.1]** The engine exposes three operations: `open`, `apply`, and `frontier`. `open` and
`apply` are the only operations that change an Episode or emit events. `frontier` MUST NOT
change any part of an Episode.

**[M4.2]** An Episode MUST handle demands one at a time, in the order the host gives them.
The core MUST NOT change the State except in response to a demand.

### 4.1 `open(M, limits)`

**[M4.3]** The core MUST validate M against [M3.1]–[M3.10], [M3.17], and the uniqueness
of `id`. If validation fails, `open` MUST return the reason code `invalid-material` and
MUST NOT create an Episode.

**[M4.4]** The core MUST set each Budget's `limit` from `limits` and its `spent` to zero.
It MUST then add every root to `disclosed`, in the order M lists them, and add each root's
cost to `spent`.

**[M4.5]** For each root with `covers = pending`, the core MUST request an extension from
the Material Provider ([Section 6.2](#62-material-provider)), in the order M lists the roots. It MUST buffer the results
and validate each against [M3.12]–[M3.15]. If a request fails, `open` MUST return the reason
code `extension-failed`. If a result is invalid, `open` MUST return `extension-invalid`. In
both cases `open` MUST NOT create an Episode. Otherwise it MUST commit each extension
in order and emit `material_extended` for each.

**[M4.6]** The core MUST NOT request an extension for a root with `covers = unbounded`.

**[M4.7]** The core MUST then emit `episode_opened`, emit `limit_crossed` for each
`gradient` budget whose `spent` exceeds `limit`, and run `check_stop` ([Section 4.4](#44-check_stope)).

### 4.2 `apply(E, D)`

**[M4.8]** If `E.status ≠ open`, the core MUST reject D with reason `not-open`.

**[M4.9]** For `disclose` and `withdraw`, the core MUST remove from `D.units` every id that
repeats an earlier id in the list, and keeps the first occurrence. The list U that
results defines the order of application.

**[M4.10]** **A demand is atomic.** The core MUST do one of two things. It applies every
unit of the demand and emits the events of [Section 5](#5-events). Or it rejects the demand, changes nothing in
the State or the Material, and emits only `demand_rejected`.

**[M4.11]** To reject a demand, the core MUST emit `demand_rejected(D, reason)` and MUST
leave the Episode unchanged. A rejected demand MUST NOT be appended to `E.demands`.

#### 4.2.1 `disclose`

**[M4.12]** The core MUST reject the demand if any id in U is not in the Material
(`unknown-unit`) or is not available (`not-available`).

**[M4.13]** For each `wall` budget *b*, the core MUST reject the demand (`wall`) if
`b.spent + Σ cost(u, b).estimate for u in U > b.limit`. The sum is over the set U.

**[M4.14]** For each *u* in U with `covers = pending`, in order, the core MUST request an
extension ([Section 6.2](#62-material-provider)). It MUST buffer the result. It MUST validate the result against
[M3.12]–[M3.15], together with the buffered extensions so far. If a request fails
(`extension-failed`) or a result is invalid (`extension-invalid`), the core MUST reject the
demand and discard the buffer.

**[M4.15]** The core MUST then do these steps, in this order:

1. commit each buffered extension, and emit `material_extended` for each;
2. set `covers = complete` on each extended unit;
3. emit `demand_accepted(D)`;
4. for each *u* in U, in order: move *u* from `withdrawn` (if present) into `disclosed`;
   add its cost to each budget's `spent`; emit `unit_disclosed`;
5. emit `limit_crossed` for each `gradient` budget whose `spent` passed `limit` during
   step 4;
6. append D to `E.demands`;
7. run `check_stop`.

#### 4.2.2 `withdraw`

**[M4.16]** The core MUST reject the demand if any id in U is not in `disclosed`
(`not-disclosed`) or is a root (`root`).

**[M4.17]** Let W be the smallest set that contains U and every unit of `disclosed` that is
not a root and covers no unit of `disclosed` outside W. W is the named units, and every
disclosed unit that loses its last chain to a root when they go. The core MUST then do these steps, in this order:

1. emit `demand_accepted(D)`;
2. for each *w* in W, in the reverse of the disclosure order of [M3.21] (the most recently
   disclosed first): move *w* from `disclosed` to `withdrawn`; subtract its cost from each budget's
   `spent`; emit `unit_withdrawn`;
3. emit `limit_crossed` for each `gradient` budget whose `spent` passed `limit` during
   step 2;
4. append D to `E.demands`;
5. run `check_stop`.

**[M4.18]** A `withdraw` of a unit MUST also withdraw every disclosed unit that loses its
last chain to a root, so that [M3.23] holds after the demand. A unit that still covers a
disclosed unit outside W stays. It MUST NOT withdraw any other unit.

#### 4.2.3 `search`

**[M4.19]** The core MUST reject the demand if `target` is not in the Material
(`unknown-unit`), not in `disclosed` (`not-disclosed`), or does not have
`covers = unbounded` (`not-a-search-target`).

**[M4.20]** The core MUST request `search(target, query, count)` from the Selector ([Section 6.3](#63-selector)).
If the request fails, the core MUST reject the demand (`search-failed`). If the Selector
returns more than `count` hits, the core MUST reject the demand (`too-many-hits`).

**[M4.21]** Let H be the hits that are not already in the Material, and let the edges of H
be the returned edges whose finer end is in H. The core MUST drop every other returned
edge. The core MUST validate (H, edges of H) against [M3.12]–[M3.15], except that `covers` of `target` MUST remain
`unbounded`. If invalid, the core MUST reject the demand (`search-invalid`).

**[M4.22]** If `D.disclose = true`, let U′ be the hits that are available once H is added,
in the Selector's order. Before any change, the core MUST apply [M4.13] to U′, then
[M4.14] to each unit of U′ with `covers = pending`, with H counted as part of the Material.
If either fails, the core MUST reject the demand with the reason that [M4.13] or [M4.14]
gives, and MUST add no hit.

**[M4.23]** The core MUST then do these steps, in this order:

1. add H and the edges to the Material, and emit `material_extended(H, edges)`;
2. if `D.disclose = true`: commit each extension that [M4.22] buffered, emit
   `material_extended` for each, and set `covers = complete` on each extended hit;
3. emit `demand_accepted(D)`;
4. if `D.disclose = true`: for each unit of U′, in order, disclose it as in [M4.15]
   step 4; then emit `limit_crossed` as in [M4.15] step 5;
5. append D to `E.demands`;
6. run `check_stop`.

#### 4.2.4 `close`

**[M4.24]** The core MUST emit `demand_accepted(D)`, append D to `E.demands`, set
`status = satisfied`, and emit `episode_stopped(satisfied)`.

### 4.3 `frontier(E)`

**[M4.25]** `frontier` MUST return the Frontier of [M3.29], computed from the current
Episode.

### 4.4 `check_stop(E)`

**[M4.26]** If no unit is available and every unit in `disclosed` has `covers = complete`,
the core MUST set `status = complete` and emit `episode_stopped(complete)`.

**[M4.27]** Otherwise, if all three hold — no available unit fits under every `wall`; no
non-root unit is in `disclosed`; no search target is in `disclosed` — the core MUST set
`status = exhausted` and emit `episode_stopped(exhausted)`. A unit *u* fits under a wall *b* when
`b.spent + cost(u, b).estimate ≤ b.limit`.

**[M4.28]** `satisfied` is set only by `close`.

*Note.* `exhausted` means that no demand except `close` can change the State. While a
non-root unit is disclosed, a `withdraw` can make room. While a search target is
disclosed, a `search` can add units. In either case the episode is not stuck. An Episode that holds a search target never
reaches `complete`, because the target is never `complete`; it ends by `close` or
`exhausted`.

### 4.5 The order of rejection reasons

**[M4.29]** When a demand breaks more than one rule, the core MUST report the reason of the
first check that fails, in this order:

1. for every kind: `not-open`;
2. for `disclose`: for each id of U in order, `unknown-unit`, then `not-available`; then
   `wall`; then, for each unit of U with `covers = pending` in order, `extension-failed`,
   then `extension-invalid`;
3. for `withdraw`: for each id of U in order, `not-disclosed`, then `root`;
4. for `search`: `unknown-unit`; `not-disclosed`; `not-a-search-target`; `no-selector`;
   `search-failed`; `too-many-hits`; `search-invalid`; then, if `disclose = true`, `wall`,
   then `extension-failed` and `extension-invalid` as for `disclose`.

For `withdraw`, an id that is not in the Material is `not-disclosed`.

## 5. Events

**[M5.1]** The core MUST emit exactly the events of this table, with these fields, at the
points that [Section 4](#4-operations) defines.

| Event | Fields |
|---|---|
| `episode_opened` | `roots`: list of ids; `spent`: map budget id → quantity |
| `demand_accepted` | `demand`: the Demand |
| `demand_rejected` | `demand`: the Demand; `reason`: one of the reason codes of [Section 4](#4-operations) |
| `unit_disclosed` | `unit`: id; `spent`: map budget id → quantity |
| `unit_withdrawn` | `unit`: id; `spent`: map budget id → quantity |
| `material_extended` | `units`: list of Units; `edges`: list of (finer id, coarser id) |
| `limit_crossed` | `budget`: id; `spent`: quantity |
| `episode_stopped` | `status`: `satisfied`, `exhausted`, or `complete` |

**[M5.2]** Within one demand, events MUST come in the order that [M4.15], [M4.17], [M4.23],
and [M4.24] give. In particular every `material_extended` of a demand MUST precede its
`demand_accepted`.

**[M5.3]** The Event Log is the ordered list of all events of an Episode. It is the
serializable form of the State. An implementation MUST be able to reconstruct the State
from three inputs: the first Material; the limits; and the Event Log.

**[M5.4]** An implementation MUST expose the Event Log to the host.

## 6. Plug-ins and seams

### 6.1 The plug-in model

**[M6.1]** An Episode has at most one plug-in for each seam. This document defines no
chain, order, or fallback between plug-ins for one seam.

**[M6.2]** A plug-in MAY perform input and output. The core MUST NOT.

**[M6.3]** A plug-in need not be deterministic. The core MUST record each plug-in reply
that changes the Material in the Event Log (`material_extended`), and replay MUST use the
recorded reply.

**[M6.4]** The core MUST treat every value that a plug-in returns as immutable.

**[M6.5]** A plug-in MUST NOT depend on another plug-in through the core.

**[M6.6]** A plug-in MUST declare the major version of this document that it targets.

**[M6.7]** This document does not specify how a host constructs, registers, or wires
plug-ins. Before `open`, a Material and a limit for each declared budget MUST exist. The
Selector is REQUIRED only if the Material contains a unit with `covers = unbounded`.

**[M6.8]** An implementation MUST include a default Material Provider that accepts a
complete Material as data. It MUST include a default Payload Source that returns a payload
stored with the unit. Neither default reads content. An implementation MAY omit a default
Selector. A `search` with no Selector MUST be rejected with reason `no-selector`.

### 6.2 Material Provider

**[M6.9]** `build` — called by the host before an episode, or once for many episodes; the
call is not specified.
Returns a Material and budget declarations (`id`, `measure`, `form`). The result MUST
satisfy [Section 3.1](#31-strata)–[Section 3.4](#34-budget). The provider MUST keep obligations O-1 to O-4.

**[M6.10]** `extend(u)` — called by the core at the points [M4.5] and [M4.14] define.
Returns `(units, edges)` or a failure. The result MUST satisfy [M3.12]–[M3.15], each new
unit MUST refine *u*, and the result MUST contain every cover of *u* (O-4). A result that
breaks one of the checkable rules is invalid (`extension-invalid`). The core MUST NOT call `extend` for a unit whose
`covers` is not `pending`, so it never calls `extend` again for a unit whose extension it
committed. A request that fails or is invalid commits nothing: the unit stays `pending`,
and a later demand MAY cause a new request for it. The core MUST NOT call `extend` after a
stop.

### 6.3 Selector

**[M6.11]** `search(target, query, count)` — called by the core at [M4.20]. Returns
`(hits, edges)` in the Selector's order, or a failure. The result MUST contain at most
`count` hits, each hit MUST refine `target`, and (hits, edges) MUST satisfy
[M3.12]–[M3.15] with `target` left `unbounded`. The Selector MUST keep O-1 to O-3 for the
hits.

**[M6.12]** This document places no requirement on the relevance of hits to `query`.

### 6.4 Payload Source

**[M6.13]** `payload(id)` — called by the host, never by the core. Returns the payload of
the unit or a failure. The source MUST return a payload for every id in `disclosed` and
MUST keep O-3.

## 7. Obligations

**[M7.1]** An obligation is a rule that a plug-in MUST keep and the core cannot check.
Each obligation has three parts:

- a normative statement;
- a line in the conformance declaration ([Section 8.3](#83-the-conformance-declaration));
- a test template in the conformance suite, whose oracle the plug-in author supplies.

| # | Obligation | Statement | Kept by | Oracle signature |
|---|---|---|---|---|
| **O-1** | Coherence | Each reachable State MUST be a usable view of the material at its resolution. | Material Provider, Selector | `usable(disclosed) → boolean` |
| **O-2** | True coarsening | A unit MUST NOT contradict a unit that it refines. A finer unit adds; it does not correct. | Material Provider, Selector | `contradicts(coarse, fine) → boolean` |
| **O-3** | Cost honesty | The true cost of a unit's payload MUST lie within `estimate ± tolerance` in each budget's measure. | Material Provider, Selector, Payload Source | `measure(payload, budget) → quantity` |
| **O-4** | Frontier completeness | An `extend` MUST return every cover of its unit. A unit with `covers = complete` MUST have no cover outside the Material. | Material Provider | `all_covers(id) → set of ids` |

**[M7.2]** The conformance suite MUST provide one test template for each obligation. A
template MUST accept an oracle with the signature above, MUST enumerate the cases the
table implies, and MUST report a result. A template without an oracle MUST report
`not-tested`.

## 8. Conformance

**[M8.1]** An implementation conforms to this document at version *X.Y.Z* when all three
hold:

1. it passes every case of the conformance suite for *X.Y.Z*;
2. it satisfies [M2.1];
3. it publishes a conformance declaration ([Section 8.3](#83-the-conformance-declaration)).

**[M8.2]** This document defines one conformance level, **core**, in version 1.*. Later
versions MAY define levels for optional features.

### 8.3 The conformance declaration

**[M8.3]** A conformance declaration is a document that satisfies `schemas/declaration.schema.json`
and contains:

| Field | Content |
|---|---|
| `manifest_version` | The exact version of this document that the implementation targets. |
| `implementation` | `name`, `version`, `language`. |
| `names` | For each normative name of [M2.1], either the normative name or the local name. The mapping MUST be one-to-one and complete. |
| `obligations` | For each bundled plug-in and each obligation O-1 to O-4: `claimed` (boolean); if claimed, `oracle` (a description) and `result` (`pass`, `fail`, or `not-tested`). |
| `suite_result` | The result of the conformance suite run: version, cases passed, cases failed. |

**[M8.4]** The conformance suite MUST check that `names` is complete and one-to-one. The
suite drives an implementation through an adapter, and it cannot see an API name. That the
mapping matches the public API is a declared property of the implementation, not a checked
one.

**[M8.5]** The major version of the implementation MUST equal the major version of
`manifest_version`.

## 9. Permitted variance

**[M9.1]** Two implementations that conform MAY differ only in these four things:

- the type of `id`;
- the order of units within a Frontier;
- the text of a rejection reason, but not its code;
- the replies of plug-ins.

For the same first Material, limits, demands, and plug-in replies, they MUST NOT differ in
the Event Log.

## 10. Versioning and amendment

**[M10.1]** This document uses semantic versioning. A breaking change increments the
major version. A change is breaking when it makes an implementation that conforms lose
conformance, or when it changes the Event Log of a case that exists.

**[M10.2]** Before version 1.0.0, any version MAY contain a breaking change. From 1.0.0,
[M10.1] applies.

**[M10.3]** An amendment to this document MUST do three things:

1. cite the statements it changes, by identifier;
2. add or change the conformance cases that cover them, in the same change;
3. record its reason in the decision log of the project.

**[M10.4]** `CHANGELOG.md` beside this document records every version.

---

## Annex A (informative)

### A.1 Every SHOULD in this document

None in version 1.0.0. A later version that adds one MUST list it here.

### A.2 Notes on rules that are easy to misread

- **[M4.10] atomicity.** A batch of five units fails as a whole if one is not available or
  the set passes a wall. The Frontier tells a host what is available and what fits before
  it asks.
- **[M4.27] three conditions for `exhausted`.** A wall failure alone does not end an
  episode if a `withdraw` can free budget or a `search` can add units. Domains that evict
  under pressure or search a corpus depend on this.
- **[M4.18] cascade.** A `withdraw` takes with it the disclosed units that lose their last
  chain to a root, so `disclosed` stays connected and every State reads from the top. A
  unit with two parents stays while one of its parents stays. The price
  is one optimization: a host cannot keep a full text and drop the summary above it. The
  order "most recently disclosed first" is defined so that the Event Log is the same in
  every implementation.
- **[M3.30] the Frontier is free.** This document counts no cost for the Frontier. In
  domains where the Frontier itself consumes the scarce resource, a host controls its size
  with `count` on `search` and by what it shows. A later version may add a cost to the
  Frontier.
- **[M6.12] relevance.** A Selector that returns poor hits is a poor Selector. It still
  conforms. The consumer sees every hit in the Frontier before it spends on it.
- **[M5.3] replay.** The events `material_extended` and `demand_accepted` are enough in
  most cases. They are not enough for a `search` with `disclose = true` that discloses a hit
  that is already in the Material: that hit is in no `material_extended`, and only its
  `unit_disclosed` records that the Selector returned it.
- **[M3.30] the rank of a search.** The Frontier is a set, so the order in which a Selector
  returns its hits does not reach the consumer. A Selector that ranks can put the rank and
  the score into the scent of each hit. A hit that is already in the Material keeps its
  first scent ([M3.13]).
- **Where the corpus lives.** The Material is not the corpus. The Material is what an
  Episode can see. The corpus — an index, a parsed document, a store — lives behind the
  Material Provider and the Selector, which the host constructs once and keeps. The first
  Material of a retrieval episode over a large corpus is one unit: a zero-cost root with
  `covers = unbounded`. So `open` is cheap, and the expensive work is a constructor of a
  plug-in, outside this document. A provider MAY cache the result of an `extend` and return
  it at once in a later Episode; [M3.16] keeps each Episode's Material separate all the
  same.

### A.3 Rationale

This document states rules; it does not give the arguments for them. The documentation
of the project records the design rationale and the decision log.

## Annex B (normative): schemas

| File | Shape |
|---|---|
| `schemas/material.schema.json` | A Material with its strata, units, edges, and budget declarations. |
| `schemas/demand.schema.json` | A Demand of any kind. |
| `schemas/event.schema.json` | One event of the Event Log. |
| `schemas/declaration.schema.json` | A conformance declaration. |
