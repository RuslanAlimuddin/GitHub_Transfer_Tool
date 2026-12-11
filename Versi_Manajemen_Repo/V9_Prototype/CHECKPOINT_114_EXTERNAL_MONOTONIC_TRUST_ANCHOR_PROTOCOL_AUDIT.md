# Checkpoint 114 — external monotonic trust-anchor protocol audit

Branch: v9-engine-foundation
Audit type: source-informed design audit, read-only.
Status: no source/test code changes; no anchor/signing implementation.

## 1. Scope and verified source baseline

Audited source paths under Versi_Manajemen_Repo/V9_Prototype/engine_v9/:
- recovery_journal.py (blob c62a232a53dcdd2f364c656af22c6593d7fc77c1)
- recovery_event_v5.py (blob 8f56d001c349e04b206d0279ecf65d3f6e582b94)
- identity.py (blob 2974ed599d8f651ed927c3b014d2d50a0eabddb2)
- concurrency.py (blob 47ee10fc469485458ebda9e040623e1d5d19a782)
- data_paths.py (blob ba7f70a36d789dfdc8a8a74d5c288ef5921f32ad)
- policies.py (blob 20c72bc01f8c641bd98cfe80e4d7fa02517c78c5)

Verified facts:
1. recovery_journal.py declares SCHEMA_VERSION=3. journal_meta stores schema_version inside the same SQLite database. Schema creation includes operations, operation_resources, operation_events, and indexes; no external anchor table/service was found in this module.
2. Journal transactions use BEGIN IMMEDIATE and commit/rollback handling. This serializes local SQLite write transactions; it is not a distributed CAS and does not protect against restoring an older database file.
3. Journal validation checks quick_check, foreign keys, schema version, event sequence/insertion order, and operation/event consistency. These checks are valuable structural checks but do not authenticate the DB or establish its latest generation.
4. recovery_event_v5.EventEnvelope includes envelope_version, operation_id, sequence_no, idempotency_key, event_type, stage, created_at_utc, before, after, and metadata. canonical_envelope deterministically serializes this data. No signature, signer key ID, trust epoch, external generation, or anchor proof appears in this envelope definition.
5. identity.py is a CanonicalRepositoryIdentityResolver whose aliases are held in in-memory dictionaries for one coordinator lifetime. It is not a durable enrolled store identity or trust authority.
6. concurrency.py describes an in-memory FIFO coordinator with leases/owners and no TTL expiry. Its lease/owner tokens do not constitute a cross-process durable fencing epoch.
7. data_paths.py resolves a per-user local data directory and recovery.sqlite3. A local path is storage location, not anti-rollback protection.
8. policies.py concerns retry decisions and repository protection; it does not supply trust-anchor protocol semantics.

No source module implementing external monotonic anchor, CAS, quorum, key rotation synchronization, or remote trust authority was found in the audited source set. This is a bounded source audit, not a claim about every possible external system outside the repository.

## 2. Executive conclusion

**External anchor protocol is not implemented in the audited V9 source set.** Local SQLite transactions cannot be treated as a substitute. CP114 therefore defines the required protocol and adversarial acceptance criteria only.

The anchor must be a separately administered, durable, monotonic authority. It must atomically compare the caller's expected head with the current head and advance generation exactly once. It must detect forks, reject rollback, bind updates to trust epoch/key policy, and expose explicit outage and recovery semantics.

Most important invariant:
- For one enrolled store and trust domain, there is exactly one accepted head at a given generation.
- A successful update is an atomic transition from (generation g, digest d, trust epoch e) to (g+1, digest d2, e2) under explicit policy.
- Two different digests cannot both become accepted successors of the same head.
- A response timeout is not proof that the update failed; the caller must query by idempotency/request ID before retrying.
- A verifier without a fresh anchor cannot claim current anti-rollback assurance.

## 3. Anchor record and compare-and-swap contract

Conceptual record:
- trust_domain_id
- store_enrollment_id
- generation (strictly increasing unsigned integer within a defined bound)
- checkpoint_digest
- previous_checkpoint_digest
- trust_epoch
- key_policy_version
- revocation_sequence
- anchor_revision / opaque concurrency token
- accepted_request_id (for idempotent resolution)
- authority/quorum proof metadata

All fields are illustrative protocol fields, not current schema.

### 3.1 Read contract

A read returns an authenticated anchor snapshot:
- authority identity and trust domain;
- enrollment/store identity;
- current generation and checkpoint digest;
- trust epoch, key policy version, revocation sequence;
- opaque revision token;
- freshness/consistency metadata and proof of authority response.

The client must validate authority identity and response authentication. A bare JSON response, cache file, or local DB row is not an authenticated anchor.

### 3.2 CAS update contract

Input:
- expected generation;
- expected checkpoint digest;
- expected anchor revision;
- proposed generation = expected generation + 1;
- proposed previous digest = expected checkpoint digest;
- proposed new checkpoint digest;
- expected trust epoch and policy/revocation version;
- unique request_id/idempotency key;
- authorization proof from permitted signer/authority.

Atomic server-side rule:
1. Authenticate caller and bind it to store enrollment/scope.
2. Read current record under a linearizable conditional update.
3. Require all expected fields to match current state.
4. Require proposed generation = current generation + 1.
5. Require proposed previous digest = current checkpoint digest.
6. Require trust epoch and key/revocation policy to be current and allowed.
7. Validate checkpoint proof/signature and authorization.
8. Commit the new head and request-id result atomically.
9. Return a signed receipt identifying old head, new head, request ID, authority, and revision.

If expected head differs, return a conflict carrying current head proof; do not overwrite or auto-rebase. If request_id is repeated with identical payload, return the original receipt. If same request_id is reused with different payload, reject as INVALID/CONFLICT.

### 3.3 Atomicity boundary

CAS must be implemented by the authority using a transaction/consensus primitive that is linearizable for the trust domain. Client-side read-then-write is insufficient. Two clients may read the same head; only one may win the transition.

SQLite BEGIN IMMEDIATE protects concurrent writes to one local SQLite database. It does not make a separate anchor service atomic with the journal. There is no safe assumption of a single atomic transaction across local SQLite and an external authority.

## 4. State-transition matrix

| Current anchor state | Event/condition | Next state | Required behavior |
|---|---|---|---|
| UNENROLLED | Valid out-of-band enrollment approved | ENROLLED(g=0 or approved genesis) | Record trusted genesis proof; reject self-enrollment |
| ENROLLED(g,d,e) | Valid CAS successor | ENROLLED(g+1,d2,e) | One atomic winner |
| ENROLLED(g,d,e) | CAS expected head stale | ENROLLED(g,d,e) | Return CONFLICT; caller rereads and reevaluates |
| ENROLLED(g,d,e) | Same generation, different digest observed | CONFLICTED | Freeze advancement; preserve both proofs |
| ENROLLED(g,d,e) | Lower generation supplied | ENROLLED unchanged + rollback alarm | Reject rollback |
| ENROLLED(g,d,e) | Anchor cannot be reached | ANCHOR_UNAVAILABLE (observation state) | No claim of fresh anti-rollback |
| ENROLLED(g,d,e) | Response lost after possible commit | UPDATE_OUTCOME_UNKNOWN | Resolve by request_id; do not blind retry |
| ENROLLED(g,d,e) | Cached snapshot older than max policy age | STALE_CACHE | Offline limited verification only |
| ENROLLED(g,d,e) | Trust epoch rotation authorized | ROTATION_PENDING | Require policy-authorized transition proof |
| ROTATION_PENDING | New epoch activation committed | ENROLLED(g+1,d2,e+1) | Old epoch acceptance bounded by explicit cutoff |
| ENROLLED(g,d,e) | Key revocation effective | REVOCATION_PENDING/RESTRICTED | Deny disallowed signing; update revocation sequence |
| REVOCATION_PENDING | Revocation state committed and witnessed | ENROLLED_RESTRICTED(g+1,d2,e') | Enforce effective generation/time policy |
| ENROLLED | Backup restore or anchor replica disagreement | RECOVERY_REQUIRED | Freeze writes pending independent comparison |
| RECOVERY_REQUIRED | Quorum/authority proves one valid head | ENROLLED at verified head | Recovery must not decrease generation |
| RECOVERY_REQUIRED | No authoritative head can be established | TRUST_UNAVAILABLE | No silent reset or new genesis |
| CONFLICTED | Independent resolution approves canonical branch | ENROLLED at a new higher generation | Preserve fork evidence; resolution record signed |
| Any | Authority identity/signature invalid | INVALID_AUTHORITY | Reject response and enter SAFE_MODE for trust-dependent action |

The terms ANCHOR_UNAVAILABLE, STALE_CACHE, and UPDATE_OUTCOME_UNKNOWN are observation/operation states, not necessarily durable anchor states. The distinction must be explicit in API results.

## 5. Concurrent writers and fork prevention

### Scenario CW-01: two writers, same expected head
Writer A and B read (g,d). A proposes dA, B proposes dB. Exactly one CAS succeeds. The loser receives conflict and must not retry blindly using a newly fetched head; it must revalidate its checkpoint against the new state and create a new authorized proposal if still semantically valid.

### Scenario CW-02: same request retried after timeout
The anchor may have committed but the receipt was lost. Query request_id. Identical request returns the same receipt. Different payload under same request_id is rejected. Do not generate a new request_id until the original outcome is resolved.

### Scenario CW-03: split-brain replicas
A quorum/consensus-backed authority must not allow two leaders to accept divergent successors. If linearizable consistency cannot be guaranteed, service must return unavailable rather than optimistic success.

### Scenario CW-04: two signers, same generation
A signer signature does not grant authority to advance the anchor. The anchor authorization policy decides who may CAS. Two valid signatures for competing successors still produce at most one accepted head; the other is a fork/conflict record.

### Scenario CW-05: delayed stale writer
A stale client presents an old revision after a newer head has committed. CAS rejects it. Wall clock or later client timestamp cannot override revision mismatch.

### Scenario CW-06: duplicate request ID, changed payload
Reject and emit security diagnostic. Never reinterpret a request ID as a fresh update.

## 6. Anchor outage, cache, and offline semantics

| Condition | What can still be verified | What cannot be claimed | Result |
|---|---|---|---|
| Anchor reachable and response fresh/authenticated | Signature, store binding, generation/head currentness | Remote postcondition absent separate evidence | Trusted local checkpoint / CONSISTENT_LOCAL |
| Anchor unreachable, no trusted cache | Local syntax/signature if trust root available | Latest generation, anti-rollback, revocation freshness | UNAVAILABLE |
| Anchor unreachable, cache fresh under explicit bounded policy | Signature and checkpoint no newer than cached head | No rollback after cache timestamp; no unseen revocation | OFFLINE_LIMITED / UNKNOWN |
| Cache beyond max age | Historical signature only | Current trust/revocation/generation | UNKNOWN |
| Cache integrity/authentication fails | None beyond untrusted parse diagnostics | Any trust claim | INVALID |
| Authority identity mismatch | None | Any anchor claim | INVALID_AUTHORITY |
| Anchor response freshness cannot be established | Static signature may validate | Freshness/currentness | UNKNOWN |
| Offline mode configured as strict | No trust-dependent mutation | Any advancement/reconciliation requiring fresh anchor | Fail closed |

A cache must be authenticated, bound to trust domain/store, include generation/head, trust epoch, revocation sequence, issued/expiry policy, and a trusted receipt. Its storage must resist rollback or be treated as rollbackable. A locally stored timestamp does not prove freshness. A bounded offline policy necessarily accepts a window in which revocation or a newer head may be unseen; the UI/result must disclose that limitation.

## 7. Backup/restore and authority recovery

### Backup rules
- Backup anchor state with authenticated generation and quorum/authority proof.
- Restore is a data recovery operation, not permission to lower generation.
- A restored backup must compare against a surviving independent authority/replica or quorum.
- If only an old backup remains and no independent proof exists, the system cannot know whether newer accepted generations existed.
- Never initialize a fresh genesis merely because the anchor database is missing.

### Quorum/recovery rules
- Separate routine signer keys from anchor administration/recovery keys.
- Require a documented threshold/quorum policy for root/anchor recovery; no single compromised signer can re-root the trust domain.
- Record authority epoch and recovery authorization.
- Preserve old head, conflicting proposals, receipts, and recovery evidence.
- A recovery decision may select a canonical branch only with independent proof and must advance to a new generation; do not rewrite history or reuse a generation.
- If quorum cannot be assembled, remain TRUST_UNAVAILABLE.

### Disaster cases
1. One replica lost: recover from quorum, validate committed head and revision.
2. Majority/authority lost: no unilateral reset; use separately held recovery quorum.
3. Recovery quorum lost: trust domain remains unavailable; explicit administrative re-enrollment may create a new trust domain, not pretend continuity.
4. Backups all stale: cannot infer latest head; do not claim rollback protection.
5. Anchor key compromised: revoke/re-root through independent recovery authority; evaluate all receipts since compromise window.

## 8. Synchronization with key rotation and revocation

Trust epoch, key policy version, and revocation sequence must be anchor-bound and monotonically coordinated.

Recommended rotation:
1. Enroll new key under current trust authority.
2. Publish signed rotation statement binding old/new key IDs, scope, allowed algorithms, trust epoch transition, activation generation, and overlap policy.
3. Anchor accepts rotation transition only if authorized by the required current authority/quorum.
4. Verifiers accept old/new key according to generation-specific policy, not local wall-clock guesswork.
5. Commit cutover and new trust epoch at a new anchor generation.
6. Revoke old key for new signatures after cutoff; archival verification remains governed by explicit historical policy.

Recommended revocation:
- Revocation statement binds key ID, reason class, authority, effective generation/epoch, revocation sequence, and whether historical signatures are invalidated.
- A verifier must know whether it has a sufficiently fresh revocation sequence.
- If revocation freshness is required but unavailable, do not assume the key remains valid.
- A revoked key cannot authorize its own unrevocation or re-enrollment.
- A signer key must not be able to modify anchor policy unless separately authorized as trust administrator.

## 9. Acceptance test matrix

| ID | Adversarial scenario | Expected result | Must not happen |
|---|---|---|---|
| TA-A01 | Two writers CAS same expected head with different digests | Exactly one success; loser CONFLICT | Both accepted |
| TA-A02 | Two writers submit identical request ID and payload | Same original receipt | Second generation increment |
| TA-A03 | Same request ID with different payload | INVALID/CONFLICT | Payload substitution |
| TA-A04 | Timeout after server commit | Resolve by request ID; outcome initially UNKNOWN | Blind second update |
| TA-A05 | Timeout before commit | Query confirms absent; controlled retry with same request ID | New request ID without resolution |
| TA-A06 | Client read-then-write without CAS | Rejected by API contract | Last-write-wins |
| TA-A07 | Stale expected revision | CONFLICT with current authenticated head | Stale overwrite |
| TA-A08 | Generation not exactly current+1 | INVALID | Skipped generation without approved proof |
| TA-A09 | Previous digest mismatch | CONFLICT/INVALID | Broken chain |
| TA-A10 | Same generation, divergent digest | CONFLICTED/freeze | Timestamp-based winner |
| TA-A11 | Delayed writer after another commit | CAS rejected | Stale proposal accepted |
| TA-A12 | Split-brain authority leaders | No dual success; fail unavailable if quorum absent | Divergent accepted heads |
| TA-A13 | Anchor response has invalid signature | INVALID_AUTHORITY | Trust from response body alone |
| TA-A14 | Anchor response for wrong store/trust domain | INVALID | Cross-store replay |
| TA-A15 | Authority endpoint identity substituted | INVALID_AUTHORITY | Accepting TLS/name mismatch |
| TA-A16 | Anchor outage, no cache | UNAVAILABLE | Anti-rollback claim |
| TA-A17 | Anchor outage, cache within max age | OFFLINE_LIMITED/UNKNOWN | Fresh/current claim |
| TA-A18 | Cache older than max age | UNKNOWN | Use as current head |
| TA-A19 | Cache file rolled back | Detect via independent monotonic state or report UNKNOWN | Treat cache as fresh |
| TA-A20 | Cache signature/tamper fails | INVALID | Use corrupted cache |
| TA-A21 | Revocation updated after cache snapshot | UNKNOWN/offline limited | Assume no revocation |
| TA-A22 | Restore old anchor backup | RECOVERY_REQUIRED | Lower generation |
| TA-A23 | Restore backup after later head exists | Quarantine; compare independent authority | Reset to backup head |
| TA-A24 | No surviving authority and stale backup only | TRUST_UNAVAILABLE | Invent latest generation |
| TA-A25 | One replica disagrees with quorum | Quarantine replica and verify quorum proof | Choose arbitrary replica |
| TA-A26 | Quorum unavailable | TRUST_UNAVAILABLE | Single-admin emergency bypass |
| TA-A27 | Root recovery attempted by signer-only key | INVALID | Self-authorized re-root |
| TA-A28 | Root recovery threshold not met | UNAVAILABLE | Partial quorum accepted |
| TA-A29 | Valid key rotation transition | New epoch at higher generation | Epoch decrease |
| TA-A30 | Old key signs after cutoff | INVALID for new checkpoint | Ignore cutoff |
| TA-A31 | Revocation sequence moves backward | CONFLICT/INVALID | Accept stale revocation state |
| TA-A32 | Revocation authority unavailable when freshness required | UNKNOWN/UNAVAILABLE | Assume key active |
| TA-A33 | Revoked key attempts unrevocation | INVALID | Self-unrevoke |
| TA-A34 | Concurrent rotation and checkpoint CAS | One serialized authorized transition or conflict | Mixed epoch/head |
| TA-A35 | Checkpoint signature valid but anchor CAS failed | Not anchored/current | Treat signature as anchor commit |
| TA-A36 | Anchor receipt valid but journal write failed | Anchor outcome remains committed; local state UNKNOWN pending read/reconcile | Roll back anchor or duplicate generation |
| TA-A37 | Local journal BEGIN IMMEDIATE succeeds but anchor unavailable | Local transaction is not proof of anchor update | Claim global atomicity |
| TA-A38 | Offline verifier checks historical signature | Historical signature result only | Current anti-rollback claim |
| TA-A39 | Two anchor replicas report different accepted head | CONFLICT/RECOVERY_REQUIRED | Merge divergent heads automatically |
| TA-A40 | Repeated read-only audit with same snapshot | Deterministic output; no writes | Anchor/journal mutation |

## 10. Cross-system atomicity and recovery semantics

There is no safe distributed atomic commit assumption between local SQLite journal and an external anchor. The protocol must model a two-system outcome:
- Local checkpoint prepared, anchor not updated: local pending state is not trusted head.
- Anchor update committed, response lost: UPDATE_OUTCOME_UNKNOWN until request ID resolves.
- Anchor committed, local journal update failed: anchor remains authoritative; local journal must reconcile from signed receipt/read; never roll back anchor.
- Local journal claims new head but anchor remains old: conflict/invalid local claim; do not elevate it.
- Anchor and local journal disagree: use authenticated anchor proof as trust-head evidence, but verify that the checkpoint and event stream actually match; otherwise conflict.

This is not a request to implement a distributed transaction or automatic recovery. It is a contract for future design.

## 11. Priority decisions

P0:
1. Choose the external anchor authority and its linearizability/quorum guarantees.
2. Define enrollment identity and authority authentication.
3. Define CAS fields, request idempotency, receipt signature, and fork response.
4. Define offline/cache policy and max age.
5. Define backup restore and root recovery governance.
6. Bind trust epoch, key policy, and revocation sequence to anchor generation.

P1:
1. Specify rotation/revocation atomic transition policy.
2. Specify cross-system partial-outcome states and operator diagnostics.
3. Define authority replica/quorum disaster drills.
4. Add adversarial concurrency, stale cache, restore, and outage tests before implementation.

P2:
1. Monitoring and alerting for forks, stale cache, CAS conflicts, and authority health.
2. Operational runbooks and audit retention.
3. Independent review of authority deployment and recovery quorum.

## 12. Final audit boundary

Source inspection confirms local SQLite schema v3, local BEGIN IMMEDIATE transactions, deterministic event v5 envelopes, in-memory identity aliases, and in-memory coordinator leases. No external monotonic anchor/CAS implementation was found in the audited V9 source set. This is a source-informed design audit; no runtime concurrency tests, integration tests, or CI were run.

No source/test code was changed. No signing, anchor service, SQLite journal v3, transport, recovery mutation, main, V8, golden v4/v5, parser v4, auto-retry, or force-kill worker was modified.
