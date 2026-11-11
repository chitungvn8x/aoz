# ReadEmailTask Phone 07 Live Acceptance

- Result: **PASS**
- Exit code: `0`
- Device: Phone 07 — Samsung Galaxy S10+ (SM-G975U1)
- Serial: `R58M3717TZZ`
- Account: Peach
- Foreground evidence: `mResumedActivity: ActivityRecord{4f534ca u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity t223} | mCurrentFocus=Window{c49d46a u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity} | mFocusedApp=ActivityRecord{4f534ca u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity t223}`
- Normalized viewport: `(400, 844)`
- Scale: `0.37037037037037035`
- Initial state: `MAIN_CITY`
- Initial Mail badge: `True`
- Task result: `CONGRATULATIONS_REWARD_REACHED`
- Final state: `MAIN_CITY`

## Evidence

- BEFORE: `phone07_read_email_before.png` — SHA-256 `d283b04c8f2f17ad43447171d2556f3d5e952d8fe44186054b81af2270544fdb`
- AFTER: `phone07_read_email_after.png` — SHA-256 `2fc1416f4ad1b44e5eca32f87fc3739ccfaf126655a99d3bb500399748c3b45a`
- Trace: `phone07_read_email_click_trace.json` (4 clicks, 2 BACK, 0 denied)
- Log: `phone07_read_email_live.log`

## Audited actions

- Click `_click_mail` at `[259, 793]`; guard `MAIN_CITY+MAIL_BADGE+MAIL_ICON`
- Click `_click_dots` at `[377, 56]`; guard `MAIL_SCREEN+REWARD_MAIL+DOTS`
- Click `_click_select_all` at `[117, 826]`; guard `MAIL_SELECTION_MODE+SELECT_ALL`
- Click `_click_read_all_claim_all` at `[198, 820]`; guard `MAIL_ALL_SELECTED+CLAIM_ALL`
- BACK from positively detected `CONGRATULATIONS_REWARD`
- BACK from positively detected `MAIL_SCREEN`

## Safety assertions

- All clicks within 400x844: PASS
- Zero blind clicks (fresh landmark guard): PASS
- Zero BACK in MAIN_CITY: PASS
- Zero Gold/Diamonds/bag-resource actions: PASS
- Final post-condition MAIN_CITY: PASS
