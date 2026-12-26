"""Runs instead of code.py after a crash or a sagging battery.

CircuitPython answers either by stopping in safe mode, awake, which would
finish the battery off. Sleep a while instead; waking is a normal start.
"""

import alarm
import supervisor
import time

time.sleep(3) # long enough for a computer to be noticed
reason = supervisor.runtime.safe_mode_reason
if not supervisor.runtime.usb_connected and reason != supervisor.SafeModeReason.USER:
    hours = 6 if reason == supervisor.SafeModeReason.BROWNOUT else 1
    alarm.exit_and_deep_sleep_until_alarms(
        alarm.time.TimeAlarm(monotonic_time=time.monotonic() + hours * 3600))
