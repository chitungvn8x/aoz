# Army Task Forensic Report

**Audit date:** 2026-11-11 (Asia/Saigon)  
**Mode:** read-only forensic inspection; only this requested report was written  
**Scope:** four `army_task.py` copies, Git history/WIP, specified commits, `FINAL_REPORT_ARMY_COVERAGE_COMPLETION.md`, and located `PHONE_FARM_ROLLOUT_INVENTORY.md` copies  
**Verification:** byte hashes, Git HEAD/index/worktree comparisons, pairwise diffs, commit inspection, static control-flow review, evidence review, and in-memory AST parsing. No live action or side-effecting test run.

## 1. Executive verdict

There are **three implementations**, not four: AOZ_INTEGRATION current/staged content and AOZ Root are byte-identical.

1. AOZ_MIMO_ARMY is the September baseline at `f2317d6` (branch HEAD `663e2bd` leaves its Army blob unchanged).
2. AOZ_INTEGRATION/Root add GUI flow, Phone ROI adaptation, and ADR-0005 telemetry through `227a64f`, `3036b9e`, and `f49dc9c`/`139692e`.
3. AOZ_DEVICE_ISOLATION adds October collection safety commits `ed1f36f`, `ef7081c`, `43b1f04`, plus an uncommitted 1.5-second post-collect delay.

**Recommendation:** do not copy any file wholesale. Use Device Isolation collection hardening as the collection base; retain ROI/recruitment work; keep the 1.5-second WIP only after integration-gate replay; resolve drawer coordinate, countdown, schema, strict boolean parsing, recruitment postcondition, and `last_result()` defects before canonicalizing.

The September reports are historical evidence, not proof of current WIP. The resource popup was not live-triggered; later safety work post-dates the reports; a November acceptance artifact records a Phone 4 countdown `UNKNOWN` issue.

## 2. Evidence inventory and repository state

| Label | Path | Bytes | Lines | SHA-256 | Git state |
|---|---|---:|---:|---|---|
| Worktree | `D:\Automation AI Tool\AOZ_MIMO_ARMY\army_task.py` | 63,064 | 1,316 | `BAA616C1F981329E4F5C4A41FD5869E0A8844A82A0707F35D018A450FD9D66E6` | Clean; `feature/army-recruitment-collection`, HEAD `663e2bd`; Army blob `8244c1a` |
| Phone Farm WIP | `D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\army_task.py` | 77,156 | 1,632 | `32216ACD8BBAB4481894AE5D4A55747728E99DB5AE4B2EA8D2D00F1E4B98B60F` | **Unstaged +2**; HEAD `d02a873`; HEAD blob `e4f2785`, worktree `04e6cc0` |
| Integration WIP | `D:\Automation AI Tool\AOZ_INTEGRATION\army_task.py` | 69,883 | 1,453 | `FE7EBB402B166B3D03BA95C7A9A3B1BA67995FB86D41AB1233B440C697C28CEE` | **Staged +21/-1**; HEAD `bc41eea`; HEAD blob `6bd3059`, index/worktree `63a7f16` |
| Root | `D:\Automation AI Tool\AOZ\army_task.py` | 69,883 | 1,453 | `FE7EBB402B166B3D03BA95C7A9A3B1BA67995FB86D41AB1233B440C697C28CEE` | Army clean; HEAD `f49dc9c`; blob `63a7f16` |

All four files pass `ast.parse`.

### Git-state conclusion

`integration/aoz` HEAD `bc41eea` contains Army blob `6bd3059`, the blob from `3036b9e`. Current Integration is **not HEAD**: its staged overlay produces `63a7f16`, identical to Root and `f49dc9c`/`139692e`. Comparing current Integration as plain “`bc41eea`” without separating the index is incorrect.

Device HEAD contains `e4f2785` from the October frozen baseline. Its only Army worktree delta is the 1.5-second wait. Repositories contain many unrelated dirty files; none were changed.

## 3. Exact diff among all four versions

### 3.1 Pairwise matrix

| From → To | Insertions | Deletions | Identity |
|---|---:|---:|---|
| Worktree → Device | 510 | 194 | Different |
| Worktree → Integration | 224 | 87 | Different |
| Worktree → Root | 224 | 87 | Same delta as Integration |
| Device → Integration | 108 | 287 | Different |
| Device → Root | 108 | 287 | Same delta as Integration |
| Integration → Root | 0 | 0 | **Byte-identical** |

### 3.2 Complete semantic hunk ledger: Worktree → Integration/Root

The entire 224-add/87-delete delta consists of:

1. Import `roi_adapter` helpers/`AnchorType`.
2. Add `ArmyConfig.collect_only` and dict loading.
3. Make `_strip_absolute`/`_center_absolute` anchor-aware; preserve 400×652 math.
4. Store `ArmyFrame.name` and inferred anchor.
5. Replace exact-crop matching with padded search plus exact-crop fallback; try native BGR and channel-reversed pattern; store `last_match_center`.
6. Make center/strip clicks anchor-aware on non-652 captures.
7. Initialize `_last_result`.
8. Treat simultaneous Barracks/Mech labels as panel-content evidence.
9. Treat level/troop strips as present when detail back/recruit proves the detail screen.
10. Log idle scores and preserve match centers.
11. `_open_army_menu` accepts already-open menu, ESCs detail to menu, waits 1.0s and polls four times at 0.5s instead of one 1.2s check.
12. `_click_slot_idle` uses Phone match center, waits 0.8s, polls detail three times instead of one 0.6s check.
13. `_select_level` validates against `LEVEL_STRIP_OFFSETS`.
14. Make idle/collect/map-menu/level/troop geometry anchor-aware.
15. Add `close_menu_on_exit` to recruitment/collection.
16. Increment recruitment after recruit/popup handling even when `infer_training()` is `UNKNOWN`; Worktree increments only on inferred `TRAINING`.
17. Reverse unified order from recruitment→collection to **collection→recruitment**, retaining the menu.
18. Merge phase results and preserve resource termination.
19. Add `last_result()` and `status()`.

No other semantic differences exist between Worktree and Integration/Root.

### 3.3 Complete semantic hunk ledger: Integration/Root → Device

The entire 287-add/108-delete delta consists of:

1. Add `COLLECTION_NOT_VERIFIED` result/error.
2. Add `ArmySlotState`: `READY`, `NOT_READY`, `UNKNOWN`.
3. Remove `r2c3` collection ROI; it is soldier promotion, not training.
4. Define exact slots: Barracks `r1c1/r1c2`; Mech `r1c3/r2c1`.
5. Add thresholds: 0.16 at 400×652; 0.20 for Phone/non-652.
6. Add `collect_slot_id()`.
7. Track collection states, targets, and error.
8. Rewrite `detect_collect_targets()` to scan only four slots and require a current match center.
9. Remove permissive label-only ready fallback.
10. Add adapter countdown hook and conservative digit/colon OpenCV fallback.
11. Classify each slot: collect=`READY`; idle/countdown=`NOT_READY`; otherwise=`UNKNOWN`.
12. Rewrite `_click_collect()` to require validated match center, bounds/threshold, and postcondition; poll three times at 0.8s; failure is `COLLECTION_NOT_VERIFIED`.
13. Rewrite `run_collection()` to fail on invalid panel/`UNKNOWN` and block recruitment after collection failure.
14. Honor `collect_only` after successful collection.
15. Expose schema levels 1–6 although offsets remain 1–4.
16. Device worktree only: add `time.sleep(1.5)` after each verified collect.

No other semantic differences exist between Device and Integration/Root.

### 3.4 Exact staged/unstaged patches and rationale

**Integration staged patch (`bc41eea` → index): 21 additions, 1 deletion**

- initialize `self._last_result`;
- replace final ordinary direct return with `res`, assign and return it;
- add `last_result()`;
- add `status()` with lifecycle, recruited/collected progress, slots, cancel/stop.

This restores the Army part of `f49dc9c`/`139692e` ADR-0005 telemetry after `bc41eea` retained the older Army blob.

**Device unstaged patch: exactly 2 additions**

```python
# Wait 1.5s for collection float-up animation to finish before scanning next slot
time.sleep(1.5)
```

It prevents float-up animation from corrupting the next scan. Evidence under `artifacts/codex_review_20261105` says the targeted wait test passed, 52/52 targeted tests passed, and live `r2c1` collection passed. The same acceptance record marks Army **PARTIAL / OPEN ISSUE** because Phone 4 first classified a countdown as `UNKNOWN`; recruitment passed on retry.

## 4. Commit history

| Commit | Army effect | Assessment |
|---|---|---|
| `0290590` | Creates task, 13 landmarks, strips, popup contract, tests | Foundation; KEEP concepts |
| `a8af0df` | Preserve BGR; remove RGB/BGR conversion | **KEEP** |
| `f329ff1` | Crop resize; arrow `(0.65,0.50)` | Offset superseded; KEEP resize |
| `bf9a3a3` | 31×31 header; open 1.2s; ESC drawer close with 1.5s | KEEP header evidence; **DROP ESC close** |
| `8f7b453` | Arrow `(0.90,0.50)` | **KEEP**; in all current files |
| `703c61a` | Close via map/island `(20,622)`; wait 1.8s | KEEP rule/timing; VERIFY Phone x |
| `f2317d6` | Multi-collect, four idle slots, entry recovery, toast handling | KEEP grid/recovery; DROP `r2c3` collect |
| `227a64f` | GUI; collection first; retries; strip fallback | KEEP order/retries; VERIFY accounting |
| `3036b9e` | Phone ROI/anchor adaptation and match centers | **KEEP**; blob still at `bc41eea` HEAD |

Later provenance: `f49dc9c` adds staged telemetry; `ed1f36f` adds four-slot safety/postconditions; `ef7081c` splits 0.16/0.20 thresholds; `43b1f04` introduces schema 1–6 mismatch; `139692e` backs up Root Army blob; `bc41eea` has no Army delta.

## 5. Feature findings

### F1 — Multi-slot collection

- **Purpose/functions:** `detect_collect_targets`, `detect_ready_slots`, `_click_collect`, `run_collection`.
- **Worktree/Integration/Root:** **FAIL, high risk.** Five ROIs include promotion `r2c3`; ROI-center click; no postcondition; stale badge can be clicked/counted repeatedly.
- **Device:** **PASS/VERIFY.** Four real slots, actual center, per-slot threshold, postcondition, `UNKNOWN` gate, collection failure blocks recruitment.
- **Recommendation:** **KEEP Device; DROP `r2c3` and label-only fallback; VERIFY all phones.**

### F2 — Post-collection wait

- Worktree and Integration/Root: 0.5s inside click + 0.3s in loop = nominal 0.8s.
- Device HEAD: postcondition polls every 0.8s, up to 2.4s, returning when verified.
- Device WIP: additional unconditional **1.5s** after success.
- Evidence: targeted and 52/52 tests plus live collection reported PASS.
- **Recommendation:** **KEEP provisionally / VERIFY integration and slow phone.**

### F3 — Barracks/Mech idle navigation

- Four slots: Barracks `r1c1/r1c2`; Mech `r1c3/r2c1`; deterministic order.
- Historical report covers `r1c1/r1c2/r1c3`; displayed matrix did not validate built `r2c1`.
- Integration/Device add Phone centers/retries; Worktree lacks Phone anchoring.
- **Recommendation:** **KEEP; VERIFY built `r2c1` live.**

### F4 — Level/troop strips

- Reset through Level 2; select Level 1–4; odd/even troop slot 1/2.
- Report claims live L1–L4, odd/even, Barracks/Mech, L3/L4→L2 reset.
- Dynamic detail fallback helps changing highlights but weakens direct strip evidence.
- Device schema offers L5/L6 while code supports only L1–L4.
- **Recommendation:** **KEEP L1–L4/anchors; DROP L5/L6 unless implemented; VERIFY negative detail screens.**

### F5 — Recruitment success accounting

- Worktree increments only when absence-based `infer_training()` says `TRAINING`.
- Integration/Root/Device compute inference but increment regardless after recruit/popup handling.
- A missed popup or failed transition can be reported as recruited.
- **Recommendation:** **FIX/VERIFY.** Require positive countdown/training or disappearance-from-idle before increment; absence alone is insufficient.

### F6 — `use_resources=False` safety

- All versions default false. On detected popup, false sends ESC, marks termination, returns `ERR_RESOURCE_REQUIRED_NOT_ALLOWED`. Only true clicks confirm.
- Offline tests cover false, true, missing-confirm. Report says popup was **not live-triggered**.
- Defect: `bool("false")` is true in `from_dict`, so a string can enable spending. Popup false-negative has no independent guard.
- **Assessment:** PASS for typed booleans; live gap; parser **FAIL**.
- **Recommendation:** **KEEP false branch; strict-parse/reject non-booleans; VERIFY natural live popup.**

### F7 — Quick menu and Drawer Retraction Rule

- All current files open at `(0.90,0.50)`. Integration/Device poll and anchor.
- Close uses map-menu box, not ESC. Worktree yields `(20,622)` at 400×652. Integration/Root/Device BOTTOM-anchor integer math yields `(20,791)` at 400×822 (historical notes round/identify the intended Note10+ y as 792).
- Governance requires Island landmark or Note10+ `(40,792)`. `PhoneFarmAdapter.click()` has no x-edge guard. Current Phone coordinate is neither documented pair.
- ESC remains for detail/modal/unknown recovery, not explicit drawer retraction.
- **Recommendation:** **KEEP arrow/retries/1.8s/no-ESC rule; FIX/VERIFY Phone close via Island match center or validated `(40,792)`.**

### F8 — Countdown/UI classification

- Worktree/Integration/Root: no countdown landmark; collection false-negative can look like normal completion.
- Device: tri-state and countdown hook/image fallback; absence becomes `UNKNOWN` and fails.
- Tests cover branches, but November evidence records a real Phone 4 countdown `UNKNOWN`.
- **Recommendation:** **KEEP Device design; VERIFY ROIs/colors across devices/themes with diagnostic captures.**

### F9 — Fail-closed errors/retries

- Strengths: missing landmarks/config fail; bounded entry recovery; Integration/Device bounded menu/detail checks; Device postcondition error and collection gate.
- Weaknesses: high-level loops are unbounded; old versions can repeat stale collect; recruitment accounting is optimistic; generic recovery may ESC unknown overlays.
- **Recommendation:** **KEEP Device errors; add iteration budgets; preserve last state/screenshot; verify drawer never routes through generic ESC recovery.**

### F10 — Phone Farm adaptation

- `3036b9e` adds `DeviceAdapter`/`roi_adapter` TOP/CENTER/BOTTOM geometry, padded matching, and match centers; `ef7081c` splits 0.16/0.20.
- Reports claim 5/5 and zero Phone hardcodes. Static review confirms architecture but finds the computed `(20,791)` versus governed Island/`(40,792)` discrepancy and later unreported WIP.
- **Recommendation:** **KEEP architecture/threshold split; rerun exact candidate hash and update evidence with blob IDs.**

### F11 — ADR-0005 telemetry

- Integration staged/Root/Device expose `last_result()`/`status()`.
- Only final ordinary result assigns `_last_result`. `_build_result()` and early/direct returns bypass it; status omits serialized last result.
- **Recommendation:** **KEEP intent / FIX through one `_finalize_result()` path.**

## 6. Report reconciliation

### FINAL_REPORT_ARMY_COVERAGE_COMPLETION

Strengths: claims live L1–L4/odd/even/Barracks/Mech/reset; real countdowns; built `r1c1/r1c2/r1c3`; `78 PASSED, 2 SKIPPED, 0 FAILED` for Army/ROI/entry; explicitly marks resource popup not live-triggered.

Limits: predates October hardening, 1.5s WIP, and `bc41eea`; does not prove current hashes; resource safety is offline-only; displayed matrix lacks built `r2c1`; “100% production-ready” is dated.

### PHONE_FARM_ROLLOUT_INVENTORY

Four copies found. Root and Root artifact share `8AC4...`; Integration and Device share `D71A...`. Text is materially the same; byte difference is formatting/line endings. They call Army `PHONE_PRODUCTION_READY`, `FULL_E2E_5/5`, ROI-adapted, zero Phone hardcodes, safe under `use_resources=False`.

Those claims fit September architecture but should be downgraded for current WIP until countdown, drawer coordinate, schema, telemetry, recruitment proof, and delay integration are resolved.

## 7. Risk-ranked conclusions

| Severity | Finding | Action |
|---|---|---|
| Critical | Three versions can click `r2c3` promotion as Collect | **DROP** ROI; use Device map |
| High | Older collection treats false negatives as completion; no postcondition | **KEEP** Device tri-state/gate |
| High | Recruitment counts without positive training proof | **FIX/VERIFY** |
| High | String `"false"` enables resources | **FIX** strict parsing |
| High | Phone drawer computes `(20,791)` vs Island/`(40,792)` | **FIX/VERIFY** |
| Medium | Real Phone 4 countdown `UNKNOWN` | **VERIFY** per device |
| Medium | Schema exposes unsupported L5/L6 | **DROP** or implement |
| Medium | `_last_result` missing on terminal paths | **FIX** finalizer |
| Medium | Unbounded high-level loops | **ADD** budgets |
| Low | 1.5s WIP adds latency/lacks commit | **KEEP provisionally**, gate/commit |

## 8. Recommended canonical merge plan

1. Base collection on Device HEAD (`ed1f36f` + `ef7081c`), not `bc41eea` Army.
2. Move the 1.5-second targeted test into canonical tests before retaining WIP.
3. Reconcile ADR-0005 through centralized result finalization.
4. Restrict schema to L1–L4 unless 5/6 are implemented.
5. Strictly parse `use_resources`; invalid types fail.
6. Require positive recruitment postcondition.
7. Replace/validate computed `(20,791)` with Island landmark or approved `(40,792)`.
8. Run offline Army/ROI/entry gates on exact candidate; controlled Phone checks for four slots, no promotion click, multi-collect, all-device countdown, 1.5s settle, drawer retract, and natural resource popup with false.
9. Update reports with exact commit/blob hashes and classify non-live branches as controlled pass.

## 9. KEEP / DROP / VERIFY

- **KEEP:** BGR; arrow `(0.90,0.50)`; collection-first; four idle slots; ROI anchors; Device four collect slots; match-center click; postcondition; tri-state; split thresholds; bounded open/detail retries; map/island no-ESC drawer rule; 1.8s retract; false default/popup branch.
- **DROP:** promotion ROI; label-only collection fallback; ESC drawer close; unsupported L5/L6 schema; optimistic recruitment count.
- **VERIFY:** 1.5s integration; all-phone countdown; Note10+ Island/`(40,792)`; natural popup false branch; built `r2c1`; dynamic strip negatives; every terminal `last_result()`.

**Overall:** **NOT READY FOR BLIND FILE COPY OR MERGE.** Device collection hardening is safest, but canonical Army remains gated by VERIFY items.
