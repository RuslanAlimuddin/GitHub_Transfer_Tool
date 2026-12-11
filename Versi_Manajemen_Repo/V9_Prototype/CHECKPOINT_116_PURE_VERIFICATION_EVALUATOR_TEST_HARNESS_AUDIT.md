# CHECKPOINT 116 — PURE VERIFICATION EVALUATOR & TEST HARNESS DESIGN AUDIT

- Branch: `v9-engine-foundation`
- Mode: read-only source/design audit
- Outcome: design contract and adversarial test specification completed
- No production implementation or test execution in this checkpoint.

## 1. Executive decision

CP116 translates the CP115 trust-decision requirements into a proposed pure evaluator contract and test-harness design. The audited V9 source has no dedicated verification evaluator, typed trust-evidence inputs, verification reason-code registry, or precedence reducer. Existing `OperationResult` is a workflow outcome model, not a trust verdict. Existing diagnostics are read-only but explicitly best-effort/non-atomic and advisory across sources.

Recommendation: create a separate, dependency-light verification package in a future explicitly approved implementation checkpoint. It must not be embedded in workflow execution, recovery journal writes, UI presentation, or remote transport. Its public function should be deterministic and side-effect-free:

`evaluate_verification(request, evidence_bundle, policy) -> VerificationResult`

No IO, clock reads, randomness, mutable global state, callbacks, plugin calls, retries, journal/coordinator access, anchor writes, cache refresh, or remote requests are permitted inside the evaluator. All time and evidence are explicit inputs.

## 2. Source and test inventory

Source files checked:

| File | Blob SHA | Audit relevance |
|---|---|---|
| `engine_v9/contracts.py` | `5dfa3ec43798bb12a54f13cf349e907ecd6a50b9` | `OperationResult` models workflow status; no trust verdict, evidence bundle, provenance, or reason registry. |
| `engine_v9/recovery_diagnostics.py` | `f9d4af97e01203b49ef867234b7ad64261fb7537` | Immutable report and allowlisted serialization; cross-source reads are best-effort/non-atomic; `cross_source_status` is advisory. |
| `engine_v9/recovery_journal.py` | `c62a232a53dcdd2f364c656af22c6593d7fc77c1` | Local journal validation/replay; no external trust authority. |
| `engine_v9/recovery_event_v5.py` | `8f56d001c349e04b206d0279ecf65d3f6e582b94` | Canonical local event representation; not signed evidence. |
| `engine_v9/__init__.py` | `23deeff386ddace78bf9a6ebe3af66474ccfab59` | Public exports contain no trust evaluator types. |
| `engine_v9/validation.py` | `ac16ec9c33a013dcf4c145d8e2fee6bbd0613a67` | Existing input-validation conventions can inform implementation but are not trust validation. |

Existing test files sampled:

| Test file | Blob SHA | Existing pattern / gap |
|---|---|---|
| `tests/test_contracts.py` | `362541270a78791fd65fdd2e2b92250d94125bc5` | `unittest`, subtests and exception assertions; tests mutation preconditions and retry policy, not trust evaluation. |
| `tests/test_safety_extensions.py` | `e728661fec4f17e2c41b9899d28a4d6483798682` | Table-driven validation and lifecycle tests; no unknown critical-field policy. |
| `tests/test_recovery_diagnostics.py` | `18e111f2b8011b4720206f90cfda7b2d70390143` | Tests read-only behavior, deterministic payload sans timestamps, redaction, and best-effort consistency; useful patterns for purity and deterministic outputs. |
| `tests/test_recovery_event_v5.py` | `54137f5b639c58d23062011c8d85d47dd1a29c7f` | Existing event-v5 validation tests; event validation is not signed trust evidence validation. |

Repository test directory contains dedicated suites for contracts, diagnostics, event v5, journal, coordinator, worker and workflow. No trust-decision evaluator or verification-result test module was found in the listed engine/tests inventory.

## 3. Proposed package boundary

Future isolated package proposal:

- `engine_v9/verification_models.py`: enums and frozen input/result dataclasses only.
- `engine_v9/verification_reasons.py`: stable reason-code registry and verdict mapping.
- `engine_v9/verification_evaluator.py`: pure validation and precedence reduction.
- `tests/test_verification_models.py`: type, normalization, strict input validation.
- `tests/test_verification_evaluator.py`: verdict mapping, precedence, permutation invariance, no-side-effect guarantees.
- `tests/test_verification_adversarial.py`: unknown fields, missing evidence, cross-binding attacks, malformed provenance.

Names are suggestions, not files that exist today. Keep these modules independent from `recovery_journal`, `coordinated_workflow`, `workflow_adapter`, UI, and transport. Do not export a new public API from `__init__.py` until its contract and compatibility impact are reviewed.

## 4. Evidence input type contract

Use frozen, explicit, typed records. Avoid a generic untyped `dict[str, Any]` as the evaluator's trusted internal representation.

### 4.1 Request scope

Required fields:
- schema/protocol version;
- expected trust-domain ID and enrolled store ID;
- expected repository stable ID (when available) and canonical owner/name;
- expected branch/ref and target object identity;
- expected operation UUID and idempotency/request ID where relevant;
- expected postcondition digest and algorithm;
- requested verification scope: `LOCAL_ONLY`, `CHECKPOINT_HEAD`, or `REMOTE_POSTCONDITION`.

All identifiers must be normalized before evaluation, but normalization must not silently merge distinct identities. If both stable repository ID and name are supplied, disagreement is INVALID, not a reason to choose one.

### 4.2 Evidence envelope

Every evidence item should carry:
- `evidence_type` from a closed enum;
- `evidence_id`;
- `schema_version`;
- `issuer_id` / authority identity;
- explicit scope binding;
- canonical payload digest and algorithm;
- observed/issued/expiry metadata with timezone-aware values;
- source revision or snapshot token;
- authentication outcome and verifier policy version;
- `critical_fields` declaration and extension metadata;
- immutable provenance reference.

The evaluator receives already-read bytes/structured values and explicit verifier outcomes. It does not fetch or authenticate network material itself in this phase. Future cryptographic verifiers must produce typed, authenticated outcomes that are not forgeable by caller-controlled booleans.

### 4.3 Evidence families

| Input type | Minimum fields | Purpose |
|---|---|---|
| `LocalJournalEvidence` | store ID, snapshot/revision token, operation ID, manifest digest, event range/count, replay status, resource state | Establish local consistency only. |
| `SignedCheckpointEvidence` | checkpoint digest, generation, previous digest, signer key ID, signature algorithm/result, trust epoch, store/domain | Bind local history to signer and policy. |
| `AnchorReceiptEvidence` | authority, generation/head digest, previous digest, request ID, CAS outcome, receipt-auth result, fetched-at/freshness | Establish authoritative monotonic head. |
| `KeyStatusEvidence` | key ID, key usage, key state, trust epoch, revocation sequence, effective-time policy | Evaluate signer eligibility. |
| `OfflineCacheEvidence` | source receipt, fetched-at, max-age, expiry, generation, epoch/revocation coverage | Bound offline/historical claims. |
| `RemotePostconditionEvidence` | authority, repository/ref/target, operation ID, nonce/sequence, expected/observed postcondition, authentication result | Prove a specific remote outcome. |

Missing optional evidence is not equivalent to a negative result. The requested scope determines which evidence is mandatory. Missing mandatory evidence generally yields UNKNOWN; inability to reach a required authority yields UNAVAILABLE; malformed or unauthenticated evidence yields INVALID.

## 5. Reason-code registry

Reason codes are stable machine identifiers, not translated UI text. Each registry entry must define:
- code string and registry version;
- mapped verdict;
- evidence family;
- severity/precedence;
- whether it is terminal for evaluation;
- safe display message key;
- whether details may be shown to a user;
- remediation category, if any.

Suggested namespace and initial mapping:

| Code | Verdict | Meaning |
|---|---|---|
| `INPUT_SCHEMA_MALFORMED` | INVALID | Required field has wrong type/format or impossible value. |
| `INPUT_CRITICAL_FIELD_UNKNOWN` | INVALID | Unknown critical field/extension. |
| `INPUT_SCOPE_MISMATCH` | INVALID | Store/repository/ref/operation binding mismatch. |
| `EVIDENCE_AUTHENTICATION_FAILED` | INVALID | Signature/authentication validation failed. |
| `EVIDENCE_DIGEST_MISMATCH` | INVALID | Canonical payload digest does not match. |
| `SIGNER_REVOKED` | INVALID | Authoritative key policy says signer revoked for this use. |
| `PROVENANCE_CHAIN_INVALID` | INVALID | Evidence provenance linkage is invalid. |
| `ANCHOR_GENERATION_FORK` | CONFLICT | Same generation has divergent authenticated heads. |
| `ANCHOR_HEAD_MISMATCH` | CONFLICT | Checkpoint and authenticated current anchor disagree. |
| `REMOTE_POSTCONDITION_CONFLICT` | CONFLICT | Authenticated observed state contradicts requested postcondition. |
| `IDENTITY_CLAIM_CONFLICT` | CONFLICT | Stable ID and canonical name/ref disagree. |
| `ANCHOR_AUTHORITY_UNAVAILABLE` | UNAVAILABLE | Required anchor authority could not be reached. |
| `REVOCATION_AUTHORITY_UNAVAILABLE` | UNAVAILABLE | Required revocation state could not be obtained. |
| `LOCAL_SNAPSHOT_UNAVAILABLE` | UNAVAILABLE | Required local snapshot could not be read. |
| `EVIDENCE_REQUIRED_MISSING` | UNKNOWN | Evidence required for requested scope is absent. |
| `REQUEST_OUTCOME_UNRESOLVED` | UNKNOWN | Anchor/remote request may have committed, but outcome is unresolved. |
| `EVIDENCE_FRESHNESS_UNPROVEN` | UNKNOWN | Current freshness cannot be established. |
| `REMOTE_POSTCONDITION_UNPROVEN` | UNKNOWN | No authenticated evidence proves the requested postcondition. |
| `LOCAL_CONSISTENCY_CONFIRMED` | CONSISTENT_LOCAL | Local snapshot and replay are consistent within stated scope. |
| `REMOTE_POSTCONDITION_VERIFIED` | REMOTE_VERIFIED | All remote verification requirements passed. |

Do not allow arbitrary callers to assign a verdict to a reason code. Registry is authoritative; unknown reason code from an untrusted evidence producer is itself a schema/policy error. Keep multiple reason codes sorted by stable registry order, not input arrival order.

## 6. Deterministic precedence reducer

Canonical precedence (highest priority first):

1. INVALID
2. CONFLICT
3. UNAVAILABLE
4. UNKNOWN
5. CONSISTENT_LOCAL
6. REMOTE_VERIFIED

Reducer rules:
- Collect all applicable reason codes before reducing.
- Verdict is the highest-priority mapped verdict among reasons.
- If no failure reason exists, select the highest positive verdict whose complete evidence requirements are met for the requested scope.
- Never infer REMOTE_VERIFIED from absence of errors.
- No remote scope requested => maximum positive verdict is CONSISTENT_LOCAL.
- A lower-priority positive reason cannot override a higher-priority negative reason.
- Stable result ordering: sorted reason codes, sorted evidence references, normalized scope fields.
- Duplicate identical reason entries are deduplicated; same reason code with conflicting parameters is INVALID.
- Reducer must be permutation-invariant: same set of facts in any order yields byte-for-byte equivalent normalized result, excluding no fields because timestamps are supplied inputs.
- Avoid using bool truthiness for evidence status; use explicit enums such as `PASS`, `FAIL`, `MISSING`, `UNAVAILABLE`, `NOT_APPLICABLE`.

Important nuance: `REMOTE_VERIFIED` has the lowest precedence rank in the fail-closed ordering because it is the least severe positive terminal verdict, not because it is less trustworthy than an error. The reducer must separate negative/indeterminate reasons from positive completion conditions to avoid accidentally selecting REMOTE_VERIFIED as a fallback.

## 7. Unknown, missing, and critical fields

Strict versioned parsing policy:

| Input condition | Required behavior |
|---|---|
| Required field missing | INVALID if schema says structurally required; UNKNOWN if evidence family is optional for current scope but not supplied. |
| Known optional field missing | Accept and represent as explicit absent/None. |
| Unknown non-critical extension | Preserve only in bounded opaque extension area or ignore per version policy; never reinterpret it as trusted evidence. |
| Unknown critical field/extension | INVALID; verifier must not silently ignore semantics it does not understand. |
| Duplicate field name in raw serialized object | INVALID; reject before conversion to ordinary dict if parser would erase duplicate-key evidence. |
| Wrong type, overflow, NaN/Infinity, invalid enum | INVALID. |
| Unsupported major schema version | UNAVAILABLE if no compatible verifier exists; INVALID if payload violates declared schema or attempts downgrade. |
| Unsupported minor version with unknown critical extension | INVALID. |
| Unsupported non-critical extension under explicit compatibility policy | Accept with warning and preserve extension digest/provenance. |
| Conflicting normalized identity values | INVALID or CONFLICT according to whether the contradiction is malformed input or two authenticated claims. |
| Missing freshness/authority metadata | UNKNOWN; if mandatory authenticated metadata is malformed, INVALID. |

Do not use a plain permissive `dict.get()` default for required security fields. Parse raw input with duplicate-key detection, strict bounds, closed enums, explicit version policy, and allowlisted fields. A field being syntactically unknown does not automatically mean the entire payload is malicious; the criticality bit and schema version policy determine the handling.

## 8. Exhaustive and property-style test design

Six verdict classes produce 64 presence/absence combinations when modeled as independent verdict signals. The test harness should enumerate all 64 subsets and assert the highest-priority present verdict. Also test all 720 permutations of the six distinct signals to prove order independence. This is a small, cheap exhaustive space.

Required groups:

| Group | Test method | Acceptance |
|---|---|---|
| EV-01 | 64 subsets of six verdict signals | Reducer selects highest precedence signal or explicit no-evidence outcome. |
| EV-02 | 720 permutations of six signals | Same normalized result for every permutation. |
| EV-03 | Pairwise all 36 ordered pairs | Higher-precedence result always wins; equal result is stable. |
| EV-04 | Duplicate reason insertion | Identical duplicate does not change result. |
| EV-05 | Conflicting duplicate reason parameters | INVALID. |
| EV-06 | Reason registry unknown code | Fail closed; no caller-defined verdict accepted. |
| EV-07 | Missing required scope binding | INVALID. |
| EV-08 | Optional evidence omitted for LOCAL_ONLY | Local verdict may reach CONSISTENT_LOCAL, never REMOTE_VERIFIED. |
| EV-09 | Remote scope but missing remote proof | UNKNOWN. |
| EV-10 | Required authority unavailable | UNAVAILABLE unless INVALID/CONFLICT already present. |
| EV-11 | Unknown critical extension | INVALID. |
| EV-12 | Unknown non-critical extension under compatible policy | Accepted with warning, no trust elevation. |
| EV-13 | Duplicate raw JSON keys | INVALID before dict conversion. |
| EV-14 | Malformed timestamp, naive timestamp, NaN/Infinity | INVALID. |
| EV-15 | Stale cache with valid signature | Not REMOTE_VERIFIED. |
| EV-16 | Revocation sequence behind anchor epoch | UNKNOWN/UNAVAILABLE per authority state; never VERIFIED. |
| EV-17 | Stable repository ID vs name mismatch | INVALID/CONFLICT per evidence authenticity. |
| EV-18 | Evidence for wrong operation ID/ref | INVALID. |
| EV-19 | Input list ordering changed | Same canonical result. |
| EV-20 | Evaluator invoked with patched IO/network/clock/random APIs | No such call occurs. |
| EV-21 | Journal/coordinator snapshots before and after evaluation | Byte/value equality; no mutation. |
| EV-22 | Same explicit inputs evaluated twice | Identical result. |
| EV-23 | Oversized evidence collection or nested payload | Rejected with bounded resource error; no partial trust verdict. |
| EV-24 | Unrecognized enum value | INVALID. |
| EV-25 | Unsupported major verifier policy | UNAVAILABLE or INVALID per compatibility/downgrade rule; never positive verdict. |
| EV-26 | Remote evidence authentic but postcondition mismatch | CONFLICT. |
| EV-27 | Remote evidence has no anti-replay nonce/sequence | UNKNOWN or INVALID per required schema; never VERIFIED. |
| EV-28 | Higher-priority INVALID plus lower-priority remote success | INVALID. |

### 8.1 Exhaustive reducer oracle

The independent reference oracle in tests should be a tiny explicit priority map, not a call back into production reducer. Enumerate all subsets from the six verdict signals. Separately enumerate permutations. Do not generate expected outputs by using the same helper under test.

### 8.2 No-side-effect checks

Use mocks/patches to fail if evaluator attempts:
- filesystem access;
- SQLite connection or journal method;
- coordinator snapshot/acquire/release;
- network/HTTP client;
- system wall-clock or monotonic clock reads;
- random/UUID generation;
- worker scheduling or UI callback.

Explicit request/evaluation timestamps are input values. This keeps evaluation deterministic and auditable.

## 9. Decision matrix — negative and incomplete inputs

| Local | Checkpoint | Anchor | Key/revocation | Remote proof | Verdict |
|---|---|---|---|---|---|
| Valid | Missing | Missing | Missing | Missing, LOCAL_ONLY scope | CONSISTENT_LOCAL |
| Valid | Invalid signature | Any | Any | Any | INVALID |
| Valid | Valid | Authenticated fork | Any | Any | CONFLICT |
| Valid | Valid | Authority offline, no acceptable cache | Any | Any | UNAVAILABLE |
| Valid | Valid | Fresh | Revocation unknown | Any | UNKNOWN or UNAVAILABLE if authority outage is explicit |
| Valid | Valid | Fresh | Revoked | Any | INVALID |
| Valid | Valid | Fresh | Valid | Remote proof absent, remote scope | UNKNOWN |
| Valid | Valid | Fresh | Valid | Authenticated but wrong postcondition | CONFLICT |
| Valid | Valid | Fresh/current | Valid | Authenticated and exact postcondition | REMOTE_VERIFIED |
| Invalid local replay | Valid | Valid | Valid | Valid | INVALID |

This table is conditional on requested scope and authority policy; no row permits a missing mandatory proof to become a positive remote verdict.

## 10. Implementation readiness gate

Do not implement until:
1. CP115 typed result/provenance contract is accepted.
2. Evidence schemas and field criticality rules are versioned.
3. Reason-code registry ownership and compatibility policy are defined.
4. Precedence behavior is specified for no-evidence, mixed-scope, and duplicate-reason cases.
5. Independent exhaustive oracle and property tests are approved.
6. Evaluator package dependency boundary is confirmed.
7. Threat model and data-redaction policy are reviewed.
8. Test matrix EV-01..EV-28 is converted into actual tests in a separately authorized implementation checkpoint.

## 11. Limitations and changes

- This checkpoint is source/design audit only.
- No production source or test source changed.
- No test suite, runtime test, integration test, or CI was run.
- No signing, key custody, anchor service, SQLite journal v3, real GitHub transport, remote mutation, or recovery mutation was implemented.
- No changes to `main`, V8, golden v4/v5, parser v4, auto-retry, or force-kill worker.
- Verdict: evaluator design is sufficiently decomposed for review, but not approved for production implementation until schemas, policy authority, and test oracle are formally accepted.

## 12. Next checkpoint — CP117

Audit typed evidence schema evolution and compatibility governance: major/minor version rules, critical extension registry, canonical serialization/duplicate-key detection, resource bounds, reason-code deprecation, verifier policy pinning, and backward-compatibility matrix. Keep read-only; no signing, anchor service, journal v3, transport, or recovery mutation.
