# ArmyTask Phone 07 Live Acceptance

- Result: **PASS**
- Exit code: `0`
- Device: Phone 07 — Samsung Galaxy S10+ (SM-G975U1)
- Serial: `R58M3717TZZ`
- Account: Peach
- Foreground evidence: `mResumedActivity: ActivityRecord{4f534ca u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity t223} | mCurrentFocus=Window{c49d46a u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity} | mFocusedApp=ActivityRecord{4f534ca u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity t223}`
- Normalized viewport: `(400, 844)`
- Scale: `0.37037037037037035`
- Initial detected state: `MAIN_CITY`
- Final detected state: `MAIN_CITY`

## Evidence

- BEFORE: `phone07_army_before.png` — SHA-256 `9346e88d5e98a4e22ea4aa5ff962db48dc9337ef5d392c87784c465125afab34`
- AFTER: `phone07_army_after.png` — SHA-256 `566c50b8b89f744d9db5d62da2902f5e002bccfa6882c798cb5135efa8874829`
- Audited trace: `phone07_army_click_trace.json` (17 permitted clicks, 3 permitted BACK, 0 denied actions)
- Detailed log: `phone07_army_live.log`

## ArmyTask result

```json
{
  "success": true,
  "result_type": "SUCCESS",
  "recruited_count": 3,
  "collected_count": 1,
  "resource_terminated": false,
  "training_slots": [
    {
      "facility": "barracks",
      "level": 1,
      "slot": 1
    },
    {
      "facility": "barracks",
      "level": 1,
      "slot": 1
    },
    {
      "facility": "mech",
      "level": 1,
      "slot": 1
    }
  ],
  "summary": "Recruited 3, Collected 1",
  "error_code": null
}
```

## Safety assertions

- `use_resources=False`: PASS
- Zero resource-confirm clicks: PASS
- BACK only in Army details: PASS
- Drawer retracted only by Island Landmark `(40, 792)`: PASS
- All clicks within `400x844`: PASS
- Final post-condition MAIN_CITY: PASS
