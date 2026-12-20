# Plan: run the camera from a Raspberry Pi 5

Status (2026-12-20): **a plan, nothing tested on a Pi yet.** Stages 1-4 can be
done on a bench with a spare Pi and a ZWO ASI585MC. Stage 5 needs a site visit.

## Why

The camera sometimes fails every exposure until it loses power
([hardware.md](hardware.md#every-exposure-fails-power-cycle-the-camera)). Today
that means power-cycling the whole enclosure, computer included. A Pi 5 can
switch off the power to its own USB ports, so omea could reset the camera by
itself. It also takes Windows, WSL and USB/IP out of the camera's path.

It will not cure a bad cable or a failing camera, only shorten the outages. And
it rests on an untested assumption: that cutting USB power alone, with the
cooler's 12 V left on, clears the hang. The bench cannot settle that, because it
needs the real camera in a real hang (stage 5).

## The design

| Machine | Job |
|---|---|
| Pi 5, 8 GB | omea: camera, sensor board, real-time products, status page, redis |
| NUC | the archive drive, movies, `alcor_process_night`, public web pages |

Frames go to the NUC over Ethernet (about 32 GB/day). The Pi must keep
capturing to its own disk while the NUC is down, and catch up afterwards.

omea's load on the NUC, at night on 2026-12-19: 17 % of one core on average,
2.9 GB of memory at peak.

What to know about a Pi 5's USB ports:

* **All four switch together**, according to
  [uhubctl](https://github.com/mvp/uhubctl); power goes off only when every port
  is off. The camera and sensor board reset together. Never boot or store data
  on a USB drive: use an SD card or NVMe.
* They share 1.6 A with a 5 V/5 A supply but only 0.6 A with a 3 A one (from
  Raspberry Pi's documentation; check it). Use the official 5 A supply. The
  camera's own draw has not been measured.

### Why not INDI?

INDI's ZWO driver uses the same ZWO library, so it is not expected to avoid the
hang. It would add a server to keep running and need a new camera interface in
omea, with the image levels rechecked, while the iris, focus and dome heater
would still need omea or a custom driver. It remains useful as an independent
check on the bench.

## What a 585MC can and cannot test

| | With the 585MC |
|---|---|
| USB power switching, and the camera coming back afterwards | yes |
| ARM camera library, `omea camera-info`, `omea snap` | yes |
| Long runs of exposures (the soak test below) | yes |
| `omea run` with the live camera | **no**: it stops on the first frame. The exposure control, star map and calibrations are built for the 294MC's (3, 1411, 1422) frames |
| omea's full processing load | yes, by replaying archived frames (stage 4) |
| Cooler, iris, focus, dome heater, the hang itself | no: needs the OMEA |

## Stage 1: is the Pi healthy?

AstroArch is fine for this stage and the next. Connect its usual power supply
and the camera:

```bash
vcgencmd get_throttled              # want throttled=0x0: no low voltage or overheating since boot
vcgencmd measure_temp
vcgencmd pmic_read_adc EXT5V_V      # want close to 5 V
journalctl -k -b | grep -iE "voltage|mmc|nvme|i/o error|usb.*(error|disconnect)"
```

Take images through INDI for a day or two, then run them again.

**Pass:** still `0x0`, and no new storage or USB errors.

## Stage 2: does USB power really go off?

Some hubs accept the command but leave the 5 V on, so look at something that
visibly uses power, such as a USB light. Work over the network: a USB keyboard
loses power too. Unplug any USB drive first.

```bash
sudo uhubctl                                          # check that 2 and 4 are the USB 3 hubs
sudo uhubctl -l 2 -a 0; sudo uhubctl -l 4 -a 0        # the light should go out
sleep 30
sudo uhubctl -l 2 -a 1; sudo uhubctl -l 4 -a 1
```

Then, with the 585MC connected, repeat it ten times, checking each time that
`lsusb` lists the camera (vendor `03c3`) and that it takes an image.

**Pass:** the light goes out, and the camera comes back all ten times.

## Stage 3: omea with the 585MC

Use a fresh 64-bit Raspberry Pi OS Lite on a separate card, which is what would
go in the enclosure. AstroArch is a rolling release, so an update could break an
unattended system.

**Stop any INDI server**: only one program can use the camera at a time.

```bash
sudo apt install git curl uhubctl usbutils libusb-1.0-0
curl -LO https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-aarch64.sh
bash Miniforge3-Linux-aarch64.sh -b -p ~/conda && ~/conda/bin/conda init bash && exec bash
```

```bash
conda create -y -n skycam python=3.14 && conda activate skycam
git clone https://github.com/tepickering/skycam-utils ~/skycam-utils
git clone https://github.com/MMTObservatory/omea_linux ~/omea_linux
pip install -e ~/skycam-utils
pip install -e "$HOME/omea_linux[test,redis]"
cd ~/omea_linux && pytest -q
```

**The camera library.** The one in `lib/` is for Intel. Copy the 64-bit ARM one,
`lib/armv8/libASICamera2.so.1.37` in ZWO's Linux SDK 1.37, to `~/asi/`. (The SDK
is `Linux_V1.37_SDK.7z` in the NUC's checkout; it is not in git.) Don't use the
older 1.18 SDK: it does not know the 585MC.

Also put the newest version in `~/asi/` to compare: 1.42 (November 2026), from
[ZWO's SDK page](https://www.zwoastro.com/software/product-sdk/). It should work
unchanged, as the structures omea uses are the same in 1.37 and 1.41, but it has
not been tried. Check [ZWO's changelog](https://releaselog.zwoastro.com/asi-camera-sdk)
for USB, exposure or ASI294 fixes since 1.37.

**USB permissions and buffer.** Without the larger buffer, big frames fail:

```bash
sudo cp ~/omea_linux/lib/99-asi.rules /etc/udev/rules.d/ && sudo udevadm control --reload
sudo sed -i 's/$/ usbcore.usbfs_memory_mb=256/' /boot/firmware/cmdline.txt    # once only; it must stay one line
sudo reboot
cat /sys/module/usbcore/parameters/usbfs_memory_mb                            # after the reboot: 256
```

**Test configuration**, `~/pi-test.toml`. **Keep redis off**: omea's default is to
publish to the MMTO's live redis server, so a bench camera would overwrite the
real readings.

```toml
[camera]
sdk_library = "/home/<user>/asi/libASICamera2.so.1.37"
name = "585"

[image]                # the central 2160 x 2160 of the 585MC's 3840 x 2160
crop_x = 840
crop_width = 2160
crop_height = 2160

[board]
enabled = false

[redis]
enabled = false
```

```bash
omea -c ~/pi-test.toml camera-info        # "USB3 host True"
omea -c ~/pi-test.toml snap --exposure 0.01 -o ~/test.fits.bz2
omea -c ~/pi-test.toml snap --exposure 20 --gain 250 -o ~/test20.fits.bz2
```

### Soak test

Both hangs on 2026-12-19 came during short daytime exposures 15 s apart. This
repeats that without omea's processing. Save it as `~/soak.py`:

```python
"""Expose every 15 s, reopening the camera after a failure as omea does."""
import sys
import time
from datetime import datetime

from omea.camera import open_camera
from omea.config import load_config

cfg = load_config(sys.argv[1])
hours = float(sys.argv[2])
cam, good, bad = None, 0, 0
end = time.monotonic() + hours * 3600
while time.monotonic() < end:
    start = time.monotonic()
    try:
        if cam is None:
            cam = open_camera(cfg.camera, cfg.image)
        cam.expose(0.014, 0)
        good += 1
    except Exception as err:
        bad += 1
        print(f"{datetime.now():%F %T} FAILED: {err}", flush=True)
        if cam is not None:
            try:
                cam.close()
            except Exception as close_err:
                print(f"  closing: {close_err}", flush=True)
            cam = None
    if (good + bad) % 240 == 0:
        print(f"{datetime.now():%F %T} good {good} bad {bad}", flush=True)
    time.sleep(max(0, 15 - (time.monotonic() - start)))
if cam is not None:
    cam.close()
print(f"finished: good {good} bad {bad}")
```

```bash
nohup python -u ~/soak.py ~/pi-test.toml 72 > ~/soak.log 2>&1 &
```

Run it with SDK 1.37 first, the version the real camera uses now, then again with
`sdk_library` pointing at 1.42.

**Pass:** 72 hours with no failures, and stage 1's checks still clean.

If it fails, run the same camera, cable and Pi under INDI on AstroArch. Failures
there too point to the Pi, the cable or ZWO's library rather than omea.

**Before a new SDK version goes on the real camera**, take frames with the old and
new versions at the same settings (including gain 250, 20 s) and compare the bias
and signal levels. A change in scaling would invalidate the photometric
zeropoints.

## Stage 4: can it keep up?

Copy one archived night (a `YYYY-MM-DD` directory, about 32 GB) to the Pi and
replay it at real speed. A simulated run uses no hardware and does not publish
to redis:

```bash
cd ~ && omea run --simulate --archive ~/2026-12-18 --start 2026-12-19T03:00 --speed 1 --data-dir ~/sim
```

`--start` is UT; 03:00 is 20:00 MST, well into the night. After an hour, look at
`http://<pi>:8081/`, `free -h` and `vcgencmd measure_temp`.

**Pass:** `"dropped": 0` in `http://<pi>:8081/api/status`, new `*_phot.csv` files
keeping up with the frames, no swapping, and no throttling.

## Code to write

1. **Automatic USB reset** in `omea/monitor.py`, off by default:
   * after 5 failed exposures in a row, close the camera and the sensor board,
     switch off both USB hubs for 30 s, switch them on, and reopen;
   * at most 3 resets in 6 hours, then keep retrying without resetting;
   * log each reset and show it on the status page, so that a fault that is
     getting worse isn't hidden;
   * let the omea user run only those `uhubctl` commands without a password.
2. **Copying frames to the NUC**, with the Pi's disk as the buffer, and deletion
   from the Pi only after the copy is checked. Decide how many days it must hold.
3. **What else reads omea's files on the NUC**: the latest-image pages,
   `latest_movie.sh`, and `mmt_position.txt`.

Test the reset on the bench by unplugging the 585MC's cable during a run. That
exercises the code, but not the hang itself.

## Stage 5: at the site

1. **If the camera is hung, first unplug only its USB cable for 30 s**, leaving
   the 12 V on. If that does not clear it, USB switching won't either, and the
   Pi loses its main advantage. If it is not hung, install the Pi anyway: the
   next hang is the test.
2. Replace the camera's USB cable.
3. Fit the Pi, its 5 A supply and Ethernet. It shares the enclosure's power
   switch, so the remote power cycle still works as a fallback.
4. Stop and disable omea on the NUC, and stop the USB watchdog there, before
   moving the camera and the sensor board to the Pi.
5. Use the production `config.toml` with the Pi's paths and `sdk_library`, not
   the test one. Work through the
   [first light checklist](hardware.md#first-light-checklist).
6. Switch USB power off and on once while watching. Check that the camera, iris,
   focus and the dome heater's settings all come back.
7. Power-cycle the enclosure and check that everything restarts by itself.

**Going back:** plug both cables into the NUC and re-enable omea and the watchdog.
Take a tested spare Pi or a cloned card: an identical Pi bought at the same time
has already failed.
