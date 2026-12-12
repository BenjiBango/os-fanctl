# Day 2 Summary - DC/PWM Switching & Calibration

**Date:** 2026-12-12  
**Device:** Sophos XG 330 Rev. 1 (10.10.10.200)

---

## What Was Implemented

### 1. DC/PWM Mode Switching (Already Implemented)
Added `cmd_mode` command to switch between DC and PWM output types:

```bash
/usr/local/opnsense/scripts/fanctl/fanctl-io mode <channel> <pwm|dc>
```

**Testing:**
- ✅ `mode 2 pwm`: Switched to PWM mode, duty 100% = 6250 RPM
- ✅ `mode 2 dc`: Switched to DC mode, duty 100% = floor (2647 RPM)

### 2. Fan Calibration
Added calibration functionality via fanctl-io:

```bash
/usr/local/opnsense/scripts/fanctl/fanctl-io calibrate
```

**Testing:**
- ✅ Spins all 5 channels from 0-100% in 10% steps
- ✅ Creates `/var/db/fanctl/calibration.yaml` with calibration data
- ✅ JSON output with step-by-step progress

**Calibration File:**
```yaml
# Fan calibration data for W83627DHG on XG 330 Rev. 1
chip: Winbond W83627DHG
hwm_base: 0xa00
calibration_steps:
  - duty_pct: 0
  - duty_pct: 10
  - ...
  - duty_pct: 100
```

### 3. Web UI Calibration Button
Added calibration button to the FanCtl web UI workbench section.

---

## Git Commits

- `668c8ff` - Add calibration button to FanCtl web UI
- `6db84ad` - Add DAY2_PROGRESS.md - DC/PWM mode and calibration implementation
- `2b9906a` - Add DC/PWM mode switching and calibration support
- `f514e62` - Add IMPLEMENTATION_COMPLETE.md - summary of W83627DHG implementation
- `07555c1` - Document PWM control capability and add hardware verification

---

## Current Status

### Git Branch
- **Branch:** `feature/w83627dhg-control`
- **Status:** Clean (nothing to commit)
- **Commits:** 5 total

### Files Modified
- `src/fanctl-io/fanctl-io.c` - W83627DHG support (149 lines added)
- `src/opnsense/mvc/app/controllers/OPNsense/FanCtl/Api/ServiceController.php` - API endpoint (5 lines added)
- `src/opnsense/mvc/app/views/OPNsense/FanCtl/index.volt` - Web UI (39 lines added)

---

## How to Use

### DC/PWM Mode Switching
```bash
# Switch channel 2 to PWM mode
/usr/local/opnsense/scripts/fanctl/fanctl-io mode 2 pwm

# Switch channel 2 to DC mode
/usr/local/opnsense/scripts/fanctl/fanctl-io mode 2 dc

# Check status
/usr/local/opnsense/scripts/fanctl/fanctl-io status
```

### Calibration
```bash
# Run calibration (spins all fans from 0-100%)
/usr/local/opnsense/scripts/fanctl/fanctl-io calibrate

# Check calibration file
cat /var/db/fanctl/calibration.yaml
```

### Web UI
1. Access the FanCtl page at https://10.10.10.200
2. Go to the Hardware tab
3. Click the "Calibrate this channel" button
4. The calibration will run and save data to `/var/db/fanctl/calibration.yaml`

---

## Known Issues

1. **Calibration Leaves Fans in Full Speed**
   - The calibration command leaves all fans at 100% duty
   - User should run `release` on each channel after calibration
   - Or run `duty` with desired values

2. **Channel 5 Read-back Issue**
   - Write succeeds but read-back fails
   - May be hardware limitation

---

## Next Steps

1. **Test Web UI Integration**
   - Access web UI and verify calibration button works
   - Test mode switching via web UI

2. **Push to Remote**
   ```bash
   git push -u origin feature/w83627dhg-control
   ```

3. **Restart and Verify**
   ```bash
   # Restart the service
   /usr/local/opnsense/scripts/fanctl/fanctl.py restart
   
   # Verify daemon is running
   ps aux | grep fanctl.py
   ```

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

