# The Conformance Suite

**Suite version:** 1.0.0 · **Targets:** manifest 1.0 · **License:** Apache-2.0

> **Language.** This document uses ASD-STE100 Simplified Technical English, Issue 8, with
> the exception that the manifest declares for BCP 14 keywords. All changes must keep both.

This suite decides if an implementation conforms to `../manifest.md` ([M8.1]). It is data
and a protocol. It gives no advantage to one programming language.

---

## 1. Parts

| Part | Content |
|---|---|
| `cases/*.json` | The cases. One file for each case. |
| `case.schema.json` | The shape of a case. Every case MUST validate against it. |
| `coverage.json` | How each normative statement is covered when no case lists it. |
| `../schemas/*.json` | The shapes of a Material, a Demand, an Event, and a declaration. |

A runner is a program that reads the cases, drives an implementation, and reports. The
project supplies one runner in `tools/conformance-runner/`. That runner is a tool and not
part of this specification. Where it disagrees with this document, the runner has a defect.

## 2. A case

A case has these parts. `case.schema.json` gives the exact shape.

| Field | Content |
|---|---|
| `id` | The name of the case. It is also the file name. |
| `title` | One line that says what the case tests. |
| `covers` | The normative statements that the case tests, by identifier. |
| `material` | The first Material. |
| `limits` | A limit for each declared budget. |
| `plugins` | The scripted plug-ins (section 3). |
| `open` | The expected result of `open`: the events, or a refusal code. |
| `steps` | The steps after `open`, in order (section 2.1). |

### 2.1 Steps

| Step | What the runner does | What it compares |
|---|---|---|
| `apply` | Sends the Demand. | The events of the demand, exactly and in order. |
| `frontier` | Asks for the Frontier. | The Frontier, as a set ([M3.30]). |
| `state` | Asks for the State. | `disclosed` in order ([M3.21]); `withdrawn` as a set; `status`. |

A `note` on a step explains the step. It is not compared.

## 3. Scripted plug-ins

A case supplies the replies of its plug-ins as data. The adapter MUST build plug-ins that
give exactly these replies.

| Field | Meaning |
|---|---|
| `extend` | For each unit id, a list of replies to `extend(id)`, in call order. A reply is `{units, edges}` or `{fail: true}`. The adapter MUST give the next reply of the list at each call for that id. |
| `search` | A list of replies to `search`, in call order, for all targets together. A reply is `{hits, edges}` or `{fail: true}`. |
| `selector` | `true` if the episode has a Selector. The default is `false`. With `false`, a `search` MUST be rejected with `no-selector` ([M6.8]). |

A call for which no reply is left is a defect of the case.

A reply of `extend` that the core requests and then discards still counts as a call. This
follows from [M4.14] and [M6.10]: a failed demand commits nothing, and a later demand
requests the extension again.

## 4. The adapter protocol

An implementation supplies an **adapter**: a program that speaks this protocol on its
standard input and output. Each message is one line of JSON. The runner sends a command;
the adapter sends exactly one reply.

| Command | Reply |
|---|---|
| `{"cmd": "hello"}` | `{"declaration": <declaration>}` — the conformance declaration ([M8.3]). |
| `{"cmd": "load", "case_id", "material", "limits", "plugins"}` | `{"ok": true}`. The adapter discards any earlier episode and prepares scripted plug-ins. |
| `{"cmd": "open"}` | `{"events": [...]}`, or `{"refused": <code>}` with `invalid-material`, `extension-failed`, or `extension-invalid`. |
| `{"cmd": "apply", "demand": <demand>}` | `{"events": [...]}` — the events of this demand only. |
| `{"cmd": "frontier"}` | A Frontier: `{"available": [...], "search_targets": [...], "budgets": {...}}`. |
| `{"cmd": "state"}` | `{"disclosed": [...], "withdrawn": [...], "status": ...}`. |
| `{"cmd": "bye"}` | `{"ok": true}`, then the adapter stops. |

The Frontier has this shape. Each available unit is `{id, scent, stratum, cost}`. Each
search target is `{id, scent}`. `budgets` maps each budget id to `{spent, limit, form,
headroom}`.

The obligation templates (section 7) use four more commands. An adapter that does not
support one MUST reply `{"unsupported": true}`.

| Command | Reply |
|---|---|
| `{"cmd": "ob.build"}` | `{"material": <Material>}` from the implementation's own Material Provider. |
| `{"cmd": "ob.extend", "id"}` | `{"units", "edges"}` or `{"fail": true}`, from the same provider. |
| `{"cmd": "ob.payload", "id"}` | `{"payload": ...}` from the implementation's Payload Source. |
| `{"cmd": "ob.oracle", "name", "args"}` | `{"result": ...}` from the oracle that the plug-in author supplies. With `args.probe = true`, the adapter only says if it supports the oracle. |

## 5. Comparison rules

1. **Events are exact.** The runner compares each event and its fields. Numbers compare
   within 1e-9. The order of events MUST be the same ([M9.1]).
2. **The Frontier is a set.** The order of `available` and `search_targets` is free
   ([M3.30]).
3. **`disclosed` is ordered; `withdrawn` is a set.**
4. **A refusal of `open` compares its code.** A rejection of a demand compares its code in
   the `demand_rejected` event. The text of a reason is not compared.

## 6. The invariant checker

A runner MUST apply these rules to every case: to the expected events when it checks the
suite itself, and to the actual events when it runs an implementation. A case whose
expected events break a rule is a defect of the case.

After each event:

- `disclosed` and `withdrawn` are disjoint ([M3.21]).
- Every root is in `disclosed` ([M3.24]).
- `disclosed` is connected: each disclosed unit that is not a root covers a disclosed
  unit ([M3.23]).
- For each budget, `spent` is the sum over `disclosed`, and each event that carries
  `spent` agrees ([M3.25]).
- No unit in `disclosed` has `covers = pending` ([M3.11]).

For each demand:

- The reason of a rejection is the first reason of [M4.29]. A rejected demand emits only
  `demand_rejected` and changes nothing ([M4.10], [M4.11]).
- An accepted demand passes every check of its kind. Its events come in the order of
  [M4.15], [M4.17], [M4.23], or [M4.24].
- Each `material_extended` equals the scripted reply that caused it ([M6.3]), and the
  extension obeys [M3.12]–[M3.15].
- After an accepted `disclose`, every `wall` holds ([M3.18]).
- `limit_crossed` is emitted for exactly the `gradient` budgets whose `spent` passed the
  limit during the demand, in the order in which the Material declares the budgets.
- A cascade withdraws exactly the named units and the disclosed units that lose their last
  chain to a root, the most recently disclosed first ([M4.17]).
- `episode_stopped` is emitted if and only if a stop condition of [M4.26]–[M4.28] holds.

For `open`, the same rules apply, with a refusal for an invalid Material ([M4.3]) or a
failed or invalid extension ([M4.5]).

## 7. The obligation templates

The core cannot check the four obligations of [M7.1]. For each one, the runner gives a
template. The template enumerates the cases; the oracle of the plug-in author decides each
one. Without an oracle, the result is `not-tested` ([M7.2]).

| Obligation | What the template does | Oracle |
|---|---|---|
| O-1 Coherence | For each unit *u* of a built and extended Material, asks if the down-set that *u* generates, with the roots, is usable. | `usable(disclosed) → boolean` |
| O-2 True coarsening | For each pair where *u* refines *v*, gets both payloads and asks if the finer contradicts the coarser. | `contradicts(coarse, fine) → boolean` |
| O-3 Cost honesty | For each unit and each budget, gets the payload, measures it, and compares with the estimate and the tolerance. | `measure(payload, budget) → number` |
| O-4 Frontier completeness | For each unit that it extends, compares the covers that the extension gave with the full set from the oracle. | `all_covers(id) → set of ids` |

The template extends `pending` units to a depth that the runner sets. The result of each
template goes into the `obligations` field of the conformance declaration ([M8.3]).

## 8. The declaration

The runner validates the declaration of `hello` against
`../schemas/declaration.schema.json`. It also checks two rules that the schema cannot:

- `names` is one-to-one ([M8.3]);
- the major version of `implementation.version` equals the major version of
  `manifest_version` ([M8.5]).

## 9. Coverage

Every normative statement of the manifest MUST be covered in one of these ways:

| Kind | Meaning |
|---|---|
| `case` | A case lists the statement in `covers`. |
| `checker` | The invariant checker of section 6 enforces it on every case. |
| `declaration` | The runner checks it on the declaration. |
| `template` | An obligation template tests it. |
| `harness` | Every run exercises it through the protocol. |
| `not-testable` | No behavior can show it. `coverage.json` gives the reason. |
| `pending` | An open question blocks it. `coverage.json` names the question. |

A runner MUST report a statement that is not covered in one of these ways.

## 10. Known gaps

- **[M8.4]** checks that the name mapping is complete and one-to-one. The suite cannot see
  an API name, so it cannot see that the mapping matches the public API.

## 11. Versions

The suite shares the version of the manifest that it targets. A change to a case that
changes an expected Event Log is a change to the manifest's meaning, and the manifest's
version changes with it ([M10.3]).
