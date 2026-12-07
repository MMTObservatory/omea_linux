"""
Proactive dome-heater control.

The board's own automatic mode heats only once the outside humidity is above
a fixed threshold, and the dome can fog well before that: under a clear sky it
radiates below the air temperature (the unheated ring reads 1-2 C under it).
:class:`DewGuard` decides from the board readings instead. It takes the heater
over when

* the outside humidity is above ``dew_rh``, or
* the unheated heater ring is within ``dew_margin`` of the dew point, or
* the camera sees fog on the dome (``fog``, from the monitor's fog index), or
* the outside or inside is below ``dew_inside_min`` (keeping the inside from
  freezing on cold, dry winter nights that the humidity rules would miss),

and hands it back to the board once the humidity has stayed ``dew_hysteresis``
below ``dew_rh`` for ``SETTLE_WINDOW`` seconds (one low reading is often just
noise) and it has had it for at least ``dew_hold`` seconds. The heater is
switched off before the board gets it back: its automatic mode leaves a heater
it finds on running.

While it has the heater it regulates rather than heating flat out: the inside
of the housing is held ``dew_inside_margin`` above
the dew point, but no colder than ``dew_inside_min``, within ``dew_band``
either way. The inside usually sits a few C above the outside air unheated,
so at moderate humidity the heater mostly stays off.

The inside is not the dome, though: its sensor follows the ring within minutes,
so that setpoint switches the heater off after 2 min on, long before the dome
warms, and on 2026-11-04 the dome fogged at 90 % that way with the inside on
target. So the heater stays on, whatever the inside reads, while

* the camera sees fog,
* the outside humidity is at least ``dew_rh_hold`` (until it is ``RH_RESUME``
  below that), or
* the ring was within ``dew_margin`` of the dew point when last unheated. A
  heated ring says nothing about the dome, so from then on the outside air
  stands in for it, less the gap the ring showed when this began (when humid
  the unheated ring is within about 1 C of the air), until that estimate is
  ``RING_RELEASE`` clear of the margin.

While held on it runs at ``dew_boost_power`` rather than ``heater_power``,
and at ``dew_fog_power`` while the camera sees fog: regulating at the lower
power avoids rapid cycling, but on a cold, clear night (2026-12-06) 50 % left
the ring at 19 C and the dome fogged, and 75 % with the ring at 32 C didn't
clear it either.

The limits come before all of that. The heater is off

* once the heater ring reaches ``dew_ring_max``, until it is below
  ``dew_ring_resume`` (the firmware drops a forced heater for good at ~35 C), and
* while the inside or the camera sensor is above ``dew_temp_max``, until both
  are back 1 C below it.

Off here means forced off with the board in manual mode, so its automatic
mode can't heat behind the guard's back.
"""

import math

TEMP_RESUME = 1.0           # C below dew_temp_max to heat again
SETTLE_WINDOW = 600.0       # s the humidity must stay low before handing back
RH_RESUME = 5.0             # % below dew_rh_hold to regulate again
RING_RELEASE = 1.5          # C beyond dew_margin to stop holding for the ring


class DewGuard:
    """Heater decisions from board readings; see the module docstring."""

    def __init__(self, cfg):
        self.cfg = cfg                      # BoardConfig
        self.state = "auto"                 # "auto" (the board's own) or "manual" (regulating)
        self.heat = False                   # in manual: heater on
        self.since = -math.inf              # time the guard took the heater
        self.reason = ""
        self.ring_hot = False
        self.too_warm = False
        self.humid = False                  # outside humidity at dew_rh_hold
        self.ring_near = False              # unheated ring near the dew point
        self.ring_gap = 0.0                 # C the air was above the ring then
        self.held = False                   # held on (fog, humid, ring): boost power
        self.fog = False                    # held on for dome fog: full power
        self._undo = ("auto", False)

    @property
    def power(self):
        """Heater power (%) for manual mode: boosted while held on."""
        if self.fog:
            return self.cfg.dew_fog_power
        return self.cfg.dew_boost_power if self.held else self.cfg.heater_power

    @property
    def on(self):
        return self.state == "manual" and self.heat

    @property
    def previous(self):
        """The state before the last switch."""
        return self._undo[0]

    def undo(self):
        """The last switch failed: go back, to try again at the next reading."""
        self.state, self.heat = self._undo

    def switch(self, state, heat, reason):
        """Record a switch; returns "on", "off" or "auto" for the board."""
        self._undo = (self.state, self.heat)
        self.state, self.heat, self.reason = state, heat, reason
        return "auto" if state == "auto" else ("on" if heat else "off")

    def _watch_ring(self, data):
        """Latch ring_near; the ring only stands for the dome while unheated."""
        c = self.cfg
        if not data.heater_on and data.temp_hot - data.dew_point <= c.dew_margin:
            if not self.ring_near:
                self.ring_gap = max(data.temp_ext - data.temp_hot, 0.0)
            self.ring_near = True
        elif (data.temp_ext - self.ring_gap - data.dew_point
              > c.dew_margin + RING_RELEASE):
            self.ring_near = False

    def _reasons(self, data, fog):
        c = self.cfg
        why = []
        if fog:
            why.append("fog on the dome")
        if data.rh_ext >= c.dew_rh:
            why.append(f"outside humidity {data.rh_ext:.0f} % >= {c.dew_rh:.0f} %")
        if self.ring_near:
            where = f"{data.temp_hot:.1f} C" if not data.heater_on else "unheated"
            why.append(f"heater ring {where} within {c.dew_margin:.1f} C "
                       f"of the dew point {data.dew_point:.1f} C")
        coldest = min(data.temp_ext, data.temp_int)
        if coldest < c.dew_inside_min:
            why.append(f"{'outside' if coldest == data.temp_ext else 'inside'} "
                       f"{coldest:.1f} C < {c.dew_inside_min:.0f} C")
        return why

    def target(self, data):
        """The inside temperature to hold while regulating."""
        c = self.cfg
        dew = data.dew_point if math.isfinite(data.dew_point) else -math.inf
        return max(dew + c.dew_inside_margin, c.dew_inside_min)

    def _regulate(self, data, ccd, fog=False):
        """Whether the heater should be on while regulating, and why."""
        c = self.cfg
        if data.temp_hot >= c.dew_ring_max:
            self.ring_hot = True
        elif data.temp_hot < c.dew_ring_resume:
            self.ring_hot = False
        warmest = max(data.temp_int, ccd if math.isfinite(ccd) else -math.inf)
        if warmest > c.dew_temp_max:
            self.too_warm = True
        elif warmest <= c.dew_temp_max - TEMP_RESUME:
            self.too_warm = False
        if data.rh_ext >= c.dew_rh_hold:
            self.humid = True
        elif data.rh_ext < c.dew_rh_hold - RH_RESUME:
            self.humid = False
        # the power goes with the hold even while a limit has the heater off,
        # so it isn't rewritten on every cycle at the ring limit
        self.held = bool(fog or self.humid or self.ring_near)
        self.fog = bool(fog)
        target = self.target(data)
        txt = (f"inside {data.temp_int:.1f} C, target {target:.1f} C "
               f"(dew point {data.dew_point:.1f} C)")
        if self.too_warm:
            sensor = f", camera sensor {ccd:.1f} C" if math.isfinite(ccd) else ""
            return False, f"inside {data.temp_int:.1f} C{sensor}, limit {c.dew_temp_max:.0f} C"
        if self.ring_hot:
            return False, f"heater ring {data.temp_hot:.1f} C, limit {c.dew_ring_max:.1f} C"
        if fog:
            return True, f"{txt}; held on: fog on the dome"
        if self.humid:
            return True, (f"{txt}; held on: outside humidity {data.rh_ext:.0f} % "
                          f"(from {c.dew_rh_hold:.0f} %)")
        if self.ring_near:
            return True, f"{txt}; held on: heater ring near the dew point"
        if data.temp_int < target - c.dew_band:
            return True, txt
        if data.temp_int > target + c.dew_band:
            return False, txt
        return self.heat, txt

    def dropped(self, data):
        """True when the heater should be on but the board has turned it off."""
        return self.on and not data.heater_on and data.temp_hot < self.cfg.dew_ring_resume

    def update(self, data, rows, fog=False, ccd=math.nan):
        """
        Feed one reading (:class:`omea.board.BoardData`), the recent history
        ``rows``, whether the camera sees dome fog, and the camera sensor
        temperature; returns "on", "off" or "auto" (hand back to the board)
        when the heater should switch, else None.
        """
        c = self.cfg
        self._watch_ring(data)
        why = self._reasons(data, fog)
        if self.state == "auto":
            if not why:
                return None
            self.since = data.time
            heat, txt = self._regulate(data, ccd, fog)
            return self.switch("manual", heat, f"{'; '.join(why)}; {txt}")
        recent = [r["rh_ext"] for r in rows
                  if data.time - SETTLE_WINDOW <= r.get("time", -math.inf) <= data.time
                  and math.isfinite(r.get("rh_ext", math.nan))]
        settled = (data.time - self.since >= c.dew_hold
                   and max(recent + [data.rh_ext]) < c.dew_rh - c.dew_hysteresis)
        if settled and not why:
            return self.switch("auto", False,
                                f"outside humidity {data.rh_ext:.0f} %")
        heat, txt = self._regulate(data, ccd, fog)
        demand = "; ".join(why) or f"outside humidity {data.rh_ext:.0f} %"
        if heat != self.heat:
            return self.switch("manual", heat, f"{txt} ({demand})")
        self.reason = f"{txt} ({demand})"
        return None
