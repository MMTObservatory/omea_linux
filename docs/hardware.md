# Connecting the camera to Linux

The OMEA 8C has two links to the host, both USB:

| Link | Windows device | Linux device | Used for |
|---|---|---|---|
| ZWO ASI294MC Pro | `USB\VID_03C3&PID_294F` | libusb (via libASICamera2) | images, sensor cooling |
| FTDI FT231X RS232 adapter | `USB Serial Port (COM3)`, `VID_0403&PID_6015` | `/dev/ttyUSB0` | temperature/humidity, dome heater, focus, iris |

Only one program can own each device. **Stop Skywatch (and its "Dome heating"
window) before attaching them to Linux.** The dome heater keeps running on its
own without any software: it works from thresholds stored in the camera.

## Under WSL2 (the current Windows host)

WSL2 reaches USB devices through [usbipd-win](https://github.com/dorssel/usbipd-win).
The WSL kernel here (6.18) already has `usbip`, `vhci-hcd` and `ftdi_sio`.

On Windows, once, as Administrator:

```powershell
winget install usbipd
usbipd bind --hardware-id 03c3:294f          # ZWO camera
usbipd bind --hardware-id 0403:6015          # FTDI serial adapter
```

Binding persists; after it, attaching needs no elevation. Attaching is kept up
by [windows/omea-usbip.ps1](../windows/omea-usbip.ps1), a watchdog that runs
from log-in in a hidden window. Every 30 s it starts WSL if it is not running
(with systemd and linger that also starts omea) and checks with `lsusb` that
both devices are visible in WSL; a device missing on two checks in a row is
detached (clearing a stale "Attached" left by a WSL restart) and attached
again. It replaces `usbipd attach --auto-attach`, whose processes exit when WSL
shuts down: on 2026-11-09 Windows Update installed a new WSL, which stopped WSL
for four hours and left both devices unattached after it was restarted.
usbipd-win 5.3 itself re-attaches a bound device after a plain detach or
replug within about a second; the watchdog covers what that misses. On this
host:

* `C:\Users\skycam\omea\omea-usbip.ps1` is the script; it logs to
  `%LOCALAPPDATA%\omea-usbip.log` (start-up, and each repair). Only one copy
  runs (a named mutex), so running it again by hand is harmless.
* `windows/omea-usbip.cmd` is in the Startup folder
  (`shell:startup`) next to the "Ubuntu" shortcut that starts WSL at log-in.
* The "Skywatch" startup shortcut was moved to
  `C:\Users\skycam\omea\disabled-startup\`; put it back (and remove
  `omea-usbip.cmd`) to return to Skywatch.
* The script stops Skywatch if it is running. Windows reopens apps left open
  at shutdown unless "Automatically save my restartable apps" (Settings >
  Accounts > Sign-in options) is turned off.

To install on another host, copy `omea-usbip.ps1` (with CRLF line endings) to
`%USERPROFILE%\omea\` and `omea-usbip.cmd` to `shell:startup`.

In WSL:

```bash
lsusb                                        # 03c3:294f ZWO, 0403:6015 FTDI
sudo usermod -aG dialout $USER               # /dev/ttyUSB0
# the ASI SDK needs a usbfs buffer larger than one 23 MB frame (default 16 MB);
# without it every exposure fails. usbcore is a module that WSL loads only at
# the first usbipd attach, so set it as a module option (a tmpfiles.d rule
# runs too early at boot)
echo 'options usbcore usbfs_memory_mb=256' | sudo tee /etc/modprobe.d/usbfs.conf
echo 256 | sudo tee /sys/module/usbcore/parameters/usbfs_memory_mb   # now
loginctl enable-linger $USER                 # run the user service from WSL boot
```

The camera's device node is world-writable under WSL, so `lib/99-asi.rules` is
only needed on a native Linux machine.

### USB/IP caveat

The camera is a USB 3 device and a full RAW16 frame is 23 MB. USB/IP carries
it over the Hyper-V virtual network, so expect readout to take longer than on
bare metal (Skywatch reports ~1.9 s). At one frame every 15-35 s that is fine,
but if `omea snap` shows timeouts or corrupt frames, try a lower
`[camera] usb_bandwidth`, or run on a native Linux machine instead. The software
does not care which.

## Every exposure fails: power-cycle the camera

Symptom: frames stop, and the log repeats this every ~12 s:

```
INFO omea.camera: opened ZWO ASI294MC Pro ...
ERROR omea.monitor: exposure failed: exposure failed; reopening the camera
```

The camera still enumerates (`lsusb`), opens and accepts settings, but the SDK
returns `EXP_FAILED` for every exposure. The USB watchdog sees nothing wrong,
because the device is still visible in WSL.

**Fix: cut all power to the enclosure** for about 30 s with its remote power
switch, then restore it. The one switch feeds both the computer and the
camera's 12 V supply. If the computer still responds, limit the damage an
abrupt power cut can do to its disks:

1. In WSL: `systemctl --user stop omea`, then `sync`.
2. In Windows: `wsl --shutdown`, then cut the power promptly (the watchdog
   restarts WSL within about 30 s).

Do not shut Windows down first unless the BIOS is known to power on whenever
power returns: if it is set to "last state", the computer may stay off after a
clean shutdown and need a visit.

This has been needed
three times, two of them on one day:

| Date | What happened |
|---|---|
| 2026-11-06 | every exposure failed until a full power cycle |
| 2026-12-19 | failed from 13:36:57; frames resumed at 15:06:19 after the computer and camera were both power-cycled |
| 2026-12-19 | failed again from 16:58:14, under 2 h after that recovery; frames resumed at 22:56:29 after another power cycle |

In the first 2026-12-19 hang these were tried first and did **not** help: omea's own
close/reopen (hundreds of times), stopping omea and detaching and re-attaching
the camera with `usbipd`, and restarting Windows. So go straight to the power
cycle.

The camera's electronics run on USB power; the 12 V supply is only for the
cooler. Cutting USB power alone may therefore be enough, but that is untested.
To test it on site during a hang, unplug only the USB cable for 30 s, leaving
the 12 V on. If that works, a USB 3 hub with software-controlled port power in
the camera's USB line could reset the camera without touching the computer.
[raspberry-pi.md](raspberry-pi.md) is a plan to do this with a Raspberry Pi 5.

The trigger is unknown. Both 2026-12-19 hangs began during routine daytime
imaging (short exposures, gain 0, cooler off), with no errors in the omea,
kernel or Windows logs beforehand. Two in one day suggests a fault that is
getting worse, so suspect the USB cable, connectors and port first, then the
camera's power supply, then the camera itself.

To confirm recovery, look for new frames. In Nagios, the image staleness check
is the one that matters: the HTTP check goes green as soon as the web server is
back after a reboot, even if the camera is still hung.

```bash
journalctl --user -u omea -n 20 --no-pager -o cat   # "... day exp 0.0165 s gain 0 ..."
curl -s localhost:8081/api/status                   # last_frame_time, frames
```

## First light checklist

1. `omea camera-info` lists the camera and its controls.
2. `omea board` prints the firmware (expect 2.20, camera type "OMEA 8"),
   temperatures and humidity matching what Skywatch last showed.
3. `omea iris 16`, then `omea iris 2.8`: you should hear the iris.
4. `omea focus` homes the focus and drives it to 1320 steps.
5. On a clear afternoon, take a frame and compare it with the last Skywatch
   frame (same Sun, terrain fixed):

   ```bash
   omea iris 16
   omea snap --exposure 0.005 --gain 0 --fratio 16 -o new.fits.bz2 --raw new_raw.npy
   omea check-geometry new.fits.bz2 <data_dir>/<day>/<last Skywatch frame>.fits.bz2
   ```

   It must say `OK: same orientation, no shift`. It also prints the bias: it
   should be ~1930 ADU (Skywatch at offset 30). If the bias comes out at about
   a quarter of that, the SDK is returning 14-bit values unshifted; set
   `[image] adu_scale = 4.0`.
6. `omea run --no-redis` for a while, watching http://localhost:8081/.
7. After the first night, run `alcor_process_night` on it as usual and compare
   the sky-brightness and zeropoint-driven numbers (`ext_*` on a clear night
   should sit near the recent baseline). The demosaic weights are inferred, not
   copied from Skywatch, so colour terms may shift by a few hundredths of a
   magnitude; if they do, that is a new `ALCOR_ZEROPOINTS` epoch in skycam_utils.
