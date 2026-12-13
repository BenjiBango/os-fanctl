# Sophos XG 330 rev 1 fan hardware

These are observations from **one appliance** on 2026-12-12, not guarantees for every unit or
fan. A register readback is not proof of header voltage, fan movement or a safe operating floor.

## Chip and headers

The appliance has a Winbond W83627DHG, ID `0xa025`, monitoring base `0xa00`, index port `0xa05`
and data port `0xa06`. It has five tachometer inputs but only four supported control outputs.
Unplugging fans and separate supervised full-output tests identified:

| Channel | Chip name | Header | Duty register | Control register |
|---|---|---|---|---|
| 1 | SYSFAN | right, DC only | `0x01` | `0x04`, mode bits 3:2, DC/PWM bit 0 |
| 2 | CPUFAN | middle, DC/PWM | `0x03` | `0x04`, mode bits 5:4, DC/PWM bit 1 |
| 3 | AUXFAN0 | no header mapping established | `0x11` | `0x12` |
| 4 | AUXFAN1 | left, DC only | `0x61` | `0x62`, mode bits 5:4, DC/PWM bit 6 |
| 5 | AUXFAN2 | tachometer input only | none supported | none supported |

For these control registers, mode `00` is manual, `01` is thermal cruise, and a set output-type
bit means DC. Channels 1 and 2 share register `0x04`: changing one must preserve the other's bits.
The fifth tachometer is at bank 5 register `0x53`, not bank 0 register `0x55`.

## DC control and readback

In DC mode, duty bits 7:2 control the six-bit output; bits 1:0 are reserved. Treating all eight
bits as the DC duty gives misleading results. On this appliance, immediately reading a duty
write sometimes returned the previous value. Waiting 100 ms before verification enabled the
tested writes to read back correctly. The underlying cause and minimum safe delay are unknown;
a successful readback still does not establish a physical response.

During a supervised DC sweep of the middle fan, the owner reported these header voltages:

| Duty | 100% | 90% | 80% | 70% | 60% | 50% | 40% | 30% |
|---|---|---|---|---|---|---|---|---|
| Voltage (V) | 12 | 10.7 | 9.55 | 8.4 | 7.07 | 5.94 | 4.833 | 3.53 |

The owner observed that fan stop at 20%, then chose 30% for all three identical fans. This is
an **owner selection**, not three measured safe floors: the outer fans were not individually
tested at 30%, and the starting duty of a stopped fan was not established.

An owner may record `owner_selected_floor` for a channel in `/var/db/fanctl/measured.json`;
it must be an integer from 30 to 100 and is reported as selected, not measured. A higher measured
floor or recorded stall boundary takes precedence. The general floor setting alone does not
establish a channel floor.

## PWM and tachometers

In a supervised PWM 50% test, the owner reported 12 V on the middle fan's supply and observed
that the fan stopped. The cause was not established. The helper refuses W83627DHG PWM duties
below 100%; a PWM floor must not be inferred from the DC test.

Both Linux and FreeBSD reported unexpectedly high RPM values, including approximately 21,000
to 22,000 RPM at full output. Divisors changed during Linux testing and the actual speeds were
not independently validated. A single zero or unstable tachometer reading does not by itself
prove that a fan stopped; observe the fan separately. On the tested Linux live kernel,
`pwm2_mode` also returned the same value as `pwm2_enable`, so that readback alone did not prove
the electrical output mode.

## State and testing precautions

The helper saves the original control mode, duty and DC/PWM output type before takeover. Older
W83627DHG saved states without an output type cannot safely restore the original state; the
helper refuses them rather than guessing. Preserve such records and investigate the actual state.
The helper's lock does not exclude firmware or other programs that access the hardware window.
Loading the Linux `w83627ehf` driver is not read-only: initialization can change monitoring or
temperature inputs.

The optional `dc-curve.py` diagnostic uses a separate root-only helper built with
`FANCTL_DC_DIAGNOSTIC`. It is limited to CPUFAN (channel 2), DC mode and 10% steps. With the
service stopped and the owner watching, Enter lowers duty by 10%, `up` raises it, and `q`, EOF
or a signal restores the original state. Downward steps last at least 10 seconds; increases are
immediate. The optional argument chooses the starting percentage (100% by default). The test
ends after 15 minutes, monitors CPU temperature and the other two tachometers, and has an
independent restore watchdog. It does not record a safe floor.

Never use the diagnostic helper directly: it bypasses the normal hard floor and latches its
output. On FreeBSD, build and install the optional diagnostic as root-only from the repository
root:

```sh
cc -O2 -Wall -Wextra -Werror -DFANCTL_DC_DIAGNOSTIC \
  src/fanctl-io/fanctl-io.c -o fanctl-io-dc-diagnostic
install -o root -g wheel -m 700 fanctl-io-dc-diagnostic \
  /usr/local/opnsense/scripts/fanctl/fanctl-io-dc-diagnostic
install -o root -g wheel -m 700 src/opnsense/scripts/fanctl/dc-curve.py \
  /usr/local/opnsense/scripts/fanctl/dc-curve.py
```
