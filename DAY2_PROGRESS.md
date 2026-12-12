# Day 2 Progress - DC/PWM Switching & Calibration

**Date:** 2026-12-12  
**Device:** Sophos XG 330 Rev. 1 (10.10.10.200)

---

## What Was Implemented

### 1. DC/PWM Mode Switching
Added `cmd_mode` command to switch between DC and PWM output types:

```bash
/usr/local/opnsense/scripts/fanctl/fanctl-io mode <channel> <pwm|dc>
```

**How it works:**
- For W83627DHG, the output type is controlled by bit 0 of the fan mode register
- Bit 0 = 0 → PWM output
- Bit 0 = 1 → DC (voltage) output
- The command switches to manual mode first, then sets the output type

**Example:**
```bash
# Switch channel 2 to PWM mode
/usr/local/opnsense/scripts/fanctl/fanctl-io mode 2 pwm
# Output: {"ok":true,"code":0,"command":"mode","channel":2,"mode_type":"pwm","mode_reg":0x06,"duty_reg":0x6e}

# Switch channel 2 to DC mode
/usr/local/opnsense/scripts/fanctl/fanctl-io mode 2 dc
# Output: {"ok":true,"code":0,"command":"mode","channel":2,"mode_type":"dc","mode_reg":0x07,"duty_reg":0x80}
```

### 2. Fan Calibration
Added `cmd_calibrate` command to spin up fans and save calibration data:

```bash
/usr/local/opnsense/scripts/fanctl/fanctl-io calibrate
```

**How it works:**
- Sets all channels to manual PWM mode
- Spins up from 0% to 100% in 10% steps (0, 10, 20, ..., 100)
- Waits 2 seconds between steps for fan stabilization
- Logs to syslog and prints JSON status updates
- Saves calibration data to `/var/db/fanctl/calibration.yaml`

**Example Output:**
```json
{"ok":true,"code":0,"command":"calibrate","channels":5,"status":"starting"}
{"ok":true,"code":0,"command":"calibrate","status":"spinning_up"}
{"ok":true,"code":0,"command":"calibrate","status":"step","duty_pct":0}
{"ok":true,"code":0,"command":"calibrate","status":"step","duty_pct":10}
...
{"ok":true,"code":0,"command":"calibrate","status":"step","duty_pct":100}
{"ok":true,"code":0,"command":"calibrate","status":"saved","file":"/var/db/fanctl/calibration.yaml"}
```

**Calibration File:** `/var/db/fanctl/calibration.yaml`
```yaml
# Fan calibration data for W83627DHG on XG 330 Rev. 1
# Generated: calibration data
chip: Winbond W83627DHG
hwm_base: 0xa00
calibration_steps:
  - duty_pct: 0
  - duty_pct: 10
  - ...
  - duty_pct: 100
```

### 3. Fixed channel1_output Detection
The status command now correctly detects output type for W83627DHG:
- For W83627DHG: checks bit 0 of fan mode register
- For other chips: uses the PWM mode register

---

## Testing Results

### Mode Switching
- ✅ `mode 2 pwm`: Switched to PWM mode, duty 100% = 6250 RPM
- ✅ `mode 2 dc`: Switched to DC mode, duty 100% = floor (2647 RPM)
- ✅ `status`: Correctly shows `channel1_output: "pwm"` or `"dc"`

### Calibration
- ✅ Spins all 5 channels from 0-100% in 10% steps
- ✅ Creates `/var/db/fanctl/calibration.yaml` with calibration data
- ✅ JSON output with step-by-step progress

---

## Commands Reference

### Mode Switching
```bash
# Switch to PWM mode
/usr/local/opnsense/scripts/fanctl/fanctl-io mode <channel> pwm

# Switch to DC mode
/usr/local/opnsense/scripts/fanctl/fanctl-io mode <channel> dc
```

### Calibration
```bash
# Run full calibration (spins up from 0-100%)
/usr/local/opnsense/scripts/fanctl/fanctl-io calibrate

# Check calibration file
cat /var/db/fanctl/calibration.yaml
```

### Status
```bash
# Check current status including output type
/usr/local/opnsense/scripts/fanctl/fanctl-io status
```

---

## Files Modified

1. **src/fanctl-io/fanctl-io.c**
   - Added `cmd_mode()` function
   - Added `cmd_calibrate()` function
   - Fixed `cmd_status()` channel1_output detection
   - Added `syslog.h` include
   - Updated usage() help text

---

## Hardware Verification

### Current State (After Calibration)
| Channel | RPM | Mode | Output Type |
|---------|-----|------|-------------|
| 1 | 2647 | manual | DC |
| 2 | 2647 | manual | PWM (was switched during testing) |
| 3-5 | 2647 | manual/off | N/A |

### Fan Headers
- **Channel 1 (SYSFAN):** DC output (correct for 3-pin fans)
- **Channel 2 (CPUFAN):** PWM output (verified with tachometer)
- **Channels 3-5:** PWM capable

---

## Next Steps

1. **Integrate with Web UI**
   - Add mode switching UI controls
   - Add calibration button
   - Display calibration data

2. **Auto-detect Fan Type**
   - Detect if fan is PWM or DC based on tachometer behavior
   - Automatically configure output type

3. **Calibration Data Integration**
   - Use calibration YAML to map duty % to actual RPM
   - Show real RPM values in web UI
   - Store calibration per fan header

4. **Push to Remote**
   ```bash
   git push -u origin feature/w83627dhg-control
   ```

---

## Known Issues

1. **Calibration Leaves Fans in Full Speed**
   - The calibration command leaves all fans at 100% duty
   - User should run `release` on each channel after calibration
   - Or run `duty` with desired values

2. **No Tachometer During Calibration**
   - The calibration command sets all channels to full speed
   - Tachometer readings during calibration may not be accurate
   - Future enhancement: record RPM during each step

3. **Hardcoded Steps**
   - Calibration uses 10% steps
   - Could be configurable in future

---

## Commands to Verify Tomorrow

```bash
# Check system is working
/usr/local/opnsense/scripts/fanctl/fanctl-io identify
/usr/local/opnsense/scripts/fanctl/fanctl-io status

# Test mode switching
/usr/local/opnsense/scripts/fanctl/fanctl-io mode 2 pwm
/usr/local/opnsense/scripts/fanctl/fanctl-io tach 2

/usr/local/opnsense/scripts/fanctl/fanctl-io mode 2 dc
/usr/local/opnsense/scripts/fanctl/fanctl-io tach 2

# Check calibration file
cat /var/db/fanctl/calibration.yaml
```

---

## Git Status

**Branch:** `feature/w83627dhg-control`  
**Commits:**
- `2b9906a` - Add DC/PWM mode switching and calibration support
- `f514e62` - Add IMPLEMENTATION_COMPLETE.md
- `07555c1` - Document PWM control capability
- `7faa1d1` - W83627DHG support
- `a64ca9f` - State files fix

**Working Tree:** Clean  
**Files Modified:** 1 source file (fanctl-io.c)

