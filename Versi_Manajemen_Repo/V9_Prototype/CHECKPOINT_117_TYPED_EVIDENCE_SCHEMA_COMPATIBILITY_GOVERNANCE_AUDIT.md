# CHECKPOINT 117 — TYPED EVIDENCE SCHEMA EVOLUTION & COMPATIBILITY GOVERNANCE AUDIT

- Branch: `v9-engine-foundation`
- Mode: read-only design/governance audit
- Outcome: versioning, parsing, extension, resource, reason-code, and policy-pinning contracts specified
- Implementation: none
- Tests/CI: not run

## 1. Executive decision

CP117 defines compatibility governance for the proposed typed evidence/evaluator boundary from CP116. This is a design audit, not a claim that these mechanisms already exist in source. CP116 found no dedicated verification evaluator, typed evidence bundle, or reason-code registry. Its audited local event-v5 representation is canonical local data, not signed trust evidence.

Adopt strict, explicit version negotiation. Never silently reinterpret an unknown major version, unknown critical extension, deprecated reason code, or policy mismatch. Preserve forward-compatible noncritical metadata only under a bounded, explicit policy and never let it influence a trust verdict unless its semantics are registered.

## 2. Scope and evidence limitation

Baseline is CP116 report and its recorded source/test inventory and blob SHAs. This checkpoint specifies governance; it does not claim a new line-by-line source audit of implementation paths. A follow-up implementation audit must verify the actual parser entry points, raw-byte boundary, serializer, and all callers before code changes.

Out of scope: signing/key custody, external anchor service, SQLite journal v3, transport, remote mutation, recovery mutation, and changes to golden v4/v5 or parser v4.

## 3. Schema version rules

Use a two-part integer version `major.minor` for each independently versioned evidence envelope and policy document. Do not use floating-point versions.

| Condition | Required handling | Verdict / status implication |
|---|---|---|
| Same major, same minor | Parse under exact declared schema and validation rules | Continue |
| Same major, older supported minor | Parse using explicit compatibility adapter; apply defaults only where that minor's spec defines them | Continue with normalized version recorded |
| Same major, newer minor | Accept only if all unknown additions are registered noncritical extensions and no required semantics changed | Otherwise UNAVAILABLE or INVALID as specified below |
| Older major | Reject unless a separately reviewed migration adapter exists; never guess | UNAVAILABLE if unsupported; INVALID if malformed/downgrade attack |
| Newer major | Do not parse as current schema or downgrade silently | UNAVAILABLE |
| Missing/zero/negative/non-integer version | Structural failure | INVALID |
| Unsupported schema identifier or version alias | Reject | UNAVAILABLE or INVALID if contradictory |

Rules:
1. Major increments for changed meaning, removed/renamed required fields, changed canonicalization, changed security semantics, or incompatible enum/reason semantics.
2. Minor increments only for additive, backward-compatible fields/extensions whose omission has a defined meaning.
3. Patch/build versions may identify implementation releases but must not alter wire semantics and must not be used as a compatibility substitute.
4. A parser must report both the received schema version and normalized interpretation version.
5. No implicit downgrade, “best effort” coercion, or unknown enum-to-default conversion is permitted.
6. A migration adapter is pure, deterministic, version-pair-specific, and separately tested; it must not rewrite original evidence.

## 4. Critical extension registry

Each extension key is namespaced and registered with:
- immutable extension identifier and owner;
- first supported schema version and lifecycle state;
- critical/noncritical classification;
- exact value schema and maximum encoded size/depth;
- semantic effect (metadata-only or verdict-relevant);
- required verifier capability/policy version;
- deprecation and removal schedule;
- test vectors and canonicalization rules.

| Extension state | Critical | Noncritical |
|---|---|---|
| Registered and supported | Accept after strict schema validation | Accept after strict schema validation |
| Registered but verifier capability absent | UNAVAILABLE | Preserve bounded opaque bytes; ignore for verdict |
| Unknown | INVALID | Preserve bounded opaque bytes only if policy explicitly permits; never interpret |
| Deprecated but still supported | Accept only during published grace window and emit deprecation diagnostic | Same; must not change meaning |
| Retired/removed | INVALID when required/critical | Ignore only if spec explicitly says semantically inert; otherwise reject |
| Duplicate identifier | INVALID | INVALID |

Criticality is declared by schema/registry, not by an untrusted producer's self-assertion. An untrusted payload cannot downgrade a registered critical extension to noncritical. A registry update is a policy change and must be pinned/versioned.

## 5. Canonical serialization and duplicate-key boundary

Canonicalization must be specified independently of a particular Python dict or JSON library:
- UTF-8 only; reject invalid UTF-8 and lone surrogate code points.
- Reject duplicate object keys during raw-token parsing, before conversion to a map. Duplicate detection must be recursive at every object depth.
- Define exact key ordering, string escaping, Unicode normalization policy (prefer no implicit normalization; require already-normalized identifiers where specified), integer syntax, and whitespace treatment.
- Reject NaN, Infinity, -Infinity, leading-zero integers, plus-prefixed integers, and noncanonical number forms.
- Prefer integer quantities and integer UTC epoch units with an explicit unit; avoid floating-point values in security-relevant fields.
- If timestamps use RFC 3339, define exact precision, UTC/offset acceptance, leap-second policy, and canonical output independently from host locale.
- Distinguish absent, null, empty string, empty array, and empty object; do not collapse them.
- Canonicalization must be deterministic across supported OS/runtime versions; golden byte vectors are mandatory.
- Digest input is the exact canonical byte sequence, with algorithm identifier and domain separation. Canonical digest alone is not authentication.

Parser pipeline:
1. Enforce raw byte limit.
2. Decode strict UTF-8.
3. Tokenize/parse with duplicate-key detection and numeric lexical checks.
4. Enforce nesting/container/token limits during parse, not only after allocation.
5. Validate envelope and schema version.
6. Validate registered fields/extensions and cross-field invariants.
7. Produce immutable typed records.
8. Canonically serialize the typed record and compare with supplied canonical bytes/digest where applicable.

Do not parse into a normal dict first and then attempt to detect duplicate keys; the evidence has already been lost.

## 6. Resource bounds

Limits must be named, versioned policy values, not scattered magic numbers. The following are proposed initial ceilings for review, not claims about current application requirements:

| Resource | Proposed ceiling | Failure behavior |
|---|---:|---|
| Envelope raw bytes | 4 MiB | Reject before full parse |
| JSON nesting depth | 32 | INVALID |
| Object members per object | 256 | INVALID |
| Total JSON tokens/nodes | 50,000 | INVALID |
| String UTF-8 bytes | 256 KiB | INVALID |
| Array elements | 10,000 | INVALID |
| Extensions per envelope | 64 | INVALID |
| Opaque noncritical extension bytes total | 256 KiB | INVALID |
| Reason codes per result | 128 | INVALID |
| Provenance links | 256 | INVALID |
| Evidence items per request | 128 | INVALID |
| Canonicalization work | bounded by bytes × documented factor | INVALID / resource-limit rejection |

Limits should be configurable only through a verifier policy with a pinned digest. Never let the evidence payload choose its own limits. Apply bounds before expensive allocations and during recursive parsing. Distinguish resource exhaustion from evidence absence; do not return CONSISTENT_LOCAL or REMOTE_VERIFIED after truncation or partial parsing.

## 7. Reason-code lifecycle and deprecation

Reason codes are stable protocol identifiers. Display text and remediation are separate localization/UI concerns.

Lifecycle:
- ACTIVE: accepted and emitted.
- DEPRECATED: accepted for a published compatibility window; emit canonical replacement and deprecation metadata, but do not silently rewrite signed/original evidence.
- RETIRED: not emitted; accepted only by explicitly versioned legacy adapter if semantics remain unambiguous.
- FORBIDDEN: always rejected.

Rules:
1. Never reuse a retired code for a different meaning.
2. Never change a code's verdict mapping in-place. A changed mapping requires a new code and policy/schema version.
3. Unknown reason code from a source that is declared closed-world is INVALID. Unknown code in a separately designated noncritical extension can be preserved but cannot influence verdict.
4. A deprecated code must map to exactly one stable replacement or a documented terminal legacy meaning.
5. Conflicting duplicate reason records or code/parameter mismatch are INVALID.
6. Registry snapshots are immutable and content-addressed; results record the registry version/digest used.
7. Reason ordering and deduplication must be deterministic.

## 8. Verifier policy pinning

A verification result is not reproducible unless it identifies the exact policy set used. The request/evaluation context must pin:
- verifier policy ID and immutable version/digest;
- accepted schema major/minor ranges;
- critical extension registry digest;
- reason-code registry digest;
- canonicalization profile/version;
- resource-limit profile;
- accepted signature/digest algorithms (future scope);
- key usage/trust epoch/revocation policy version (future scope);
- freshness and clock assumptions supplied as explicit evidence;
- compatibility adapter identifiers and versions.

Policy selection must not be inferred from “latest” at evaluation time. A policy update must not retroactively alter an existing result. Re-evaluation under a new policy produces a new result with a new policy digest; retain the prior result for audit. If the pinned policy is unavailable or unsupported, return UNAVAILABLE, not a best-guess verdict.

## 9. Backward-compatibility matrix

| Producer schema | Verifier support | Critical extension | Expected outcome |
|---|---|---|---|
| v1.0 | v1.0 | none | Accept |
| v1.0 | v1.2 | none | Accept through explicit same-major adapter |
| v1.2 | v1.0 | only known v1.0 fields | Accept only if v1.2 additions are registered noncritical |
| v1.2 | v1.0 | unknown critical addition | INVALID |
| v2.0 | v1.x only | any | UNAVAILABLE; no downgrade |
| v1.x | v1.x | registered critical but unsupported capability | UNAVAILABLE |
| v1.x | v1.x | unknown noncritical, policy permits opaque retention | Accept; ignore for verdict |
| v1.x | v1.x | unknown noncritical, policy forbids opaque fields | INVALID |
| any | any | duplicate JSON key | INVALID |
| any | any | limit exceeded/truncated input | INVALID |
| any | any | pinned policy/registry digest unavailable | UNAVAILABLE |
| any | any | retired reason code with no approved adapter | INVALID |

Compatibility never overrides authenticity, provenance, scope binding, or freshness requirements.

## 10. Acceptance matrix

| ID | Scenario | Expected |
|---|---|---|
| CG-01 | Same-major older minor with defined defaults | Deterministic accept |
| CG-02 | Newer minor with registered noncritical extension | Accept; preserve bounded opaque data |
| CG-03 | Newer minor with unknown critical field | INVALID |
| CG-04 | Newer major | UNAVAILABLE; no downgrade |
| CG-05 | Major version zero, negative, float, or string | INVALID |
| CG-06 | Duplicate top-level key | INVALID before dict conversion |
| CG-07 | Duplicate nested key in extension | INVALID |
| CG-08 | Noncanonical integer / NaN / Infinity | INVALID |
| CG-09 | Invalid UTF-8 / lone surrogate | INVALID |
| CG-10 | Excess nesting / token count / bytes | INVALID |
| CG-11 | Payload attempts to raise its own resource limit | INVALID |
| CG-12 | Registered critical extension with unsupported verifier capability | UNAVAILABLE |
| CG-13 | Unknown noncritical extension, opaque mode enabled | Preserved but verdict-neutral |
| CG-14 | Same reason code reused with new meaning | INVALID governance test |
| CG-15 | Deprecated reason within grace window | Accept with stable replacement metadata |
| CG-16 | Retired reason without adapter | INVALID |
| CG-17 | Registry digest differs from pinned digest | UNAVAILABLE or INVALID if tampered |
| CG-18 | Policy changed after original evaluation | Old result unchanged; new evaluation uses new pin |
| CG-19 | Same input bytes/policy across runtime platforms | Byte-identical canonical output |
| CG-20 | Migration adapter applied twice | Idempotent normalized output or explicit rejection |
| CG-21 | Unknown extension order permutations | Identical normalized result |
| CG-22 | Resource cap hit after partial parse | No positive verdict |
| CG-23 | Unknown noncritical field changes verdict | Test must fail |
| CG-24 | Criticality changed by untrusted payload | INVALID |

Independent test oracle must be built from written protocol tables, not by calling the parser/reducer under test. Include cross-platform golden byte vectors and fuzz/property tests only in a later approved implementation phase.

## 11. Risk/control matrix

| Risk | Impact | Required control |
|---|---|---|
| Silent major downgrade | Accepts semantics verifier does not understand | Strict version negotiation; no fallback |
| Duplicate-key ambiguity | Different parsers see different values | Raw-token duplicate detection |
| Unbounded nested payload | CPU/memory exhaustion | Incremental limits and immutable policy caps |
| Extension criticality spoofing | Required semantics bypassed | Trusted registry controls criticality |
| Reason-code semantic drift | Historical verdict changes meaning | Immutable code mapping; new code for new semantics |
| Moving policy target | Same evidence yields different verdict silently | Pin policy/registry digests |
| Parser/runtime drift | Cross-platform digest disagreement | Canonical golden vectors and supported runtime matrix |
| Opaque extension interpreted accidentally | Unreviewed field affects verdict | Explicit verdict-neutral opaque container |

## 12. Decision and next step

CP117 is complete as a governance design checkpoint. No production source or tests were changed; no tests, runtime checks, or CI were run. The actual parser/serializer implementation must be re-mapped before any code change because the present checkpoint intentionally does not claim implementation-level findings beyond CP116.

Next: CP118 should audit provenance binding and policy/registry distribution integrity at the envelope boundary: producer identity, schema/registry digest binding, migration provenance, replay protection, and whether cached verification results can be reused across policy epochs. Remain read-only.

## 13. Safety boundary

No signing, key custody, external anchor service, SQLite journal v3, transport, remote mutation, recovery mutation, main, V8, golden v4/v5, parser v4, auto-retry, or force-kill worker changed.
