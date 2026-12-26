"""Check the timezone and DST arithmetic in wisdom.py against the tz database.

zoneinfo is an independent oracle: if dst_offset() and America/Chicago ever
disagree about a moment, one of them is wrong and it is not zoneinfo.

    ./.venv/bin/python test_time.py
"""

import calendar
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preview import SIM_DIR, install_stubs, load_code, _VPath
from zoneinfo import ZoneInfo

_VPath.roots = {"/data": SIM_DIR / "fixtures/data",
                "/secret_messages": SIM_DIR / "fixtures/secret_messages"}
install_stubs()

UTC = datetime.timezone.utc
failures = []


def zone_offset(stamp, zone):
    """Find the offset a zone was really at, according to the tz database.

    Note fromtimestamp(stamp, zone), not zone.utcoffset(utc_datetime):
    tzinfo.utcoffset() reads the wall clock fields of what it is handed and
    assumes they are already local, so a UTC datetime silently shifts every
    answer by the offset.

    Args:
        stamp: Seconds since the epoch, UTC.
        zone: A ZoneInfo.

    Returns:
        The offset in seconds.
    """
    return int(datetime.datetime.fromtimestamp(stamp, zone).utcoffset().total_seconds())


def zone_local(stamp, zone):
    """Convert a UTC timestamp to an aware datetime in zone."""
    return datetime.datetime.fromtimestamp(stamp, zone)


def check(name, got, want):
    """Record a failure unless got equals want."""
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")


def load(offset, rule):
    """Re-import wisdom.py with the given TZ_OFFSET and TZ_DST_RULE."""
    os.environ["TZ_OFFSET"] = str(offset)
    os.environ["TZ_DST_RULE"] = rule
    return load_code()


def utc_stamp(y, mo, d, h=0, mi=0):
    """Seconds since the epoch for a UTC wall clock time."""
    return calendar.timegm((y, mo, d, h, mi, 0, 0, 0, 0))


# --- offset matches the tz database, hour by hour, over ten years -----------
mod = load(-6, "US")
chicago = ZoneInfo("America/Chicago")
mismatches = 0
checked = 0
stamp = utc_stamp(2026, 1, 1)
end = utc_stamp(2036, 1, 1)
while stamp < end:
    want = zone_offset(stamp, chicago)
    got = -6 * 3600 + mod.dst_offset(stamp)
    if got != want:
        mismatches += 1
        if mismatches <= 3:
            failures.append(f"offset at {zone_local(stamp, chicago)}: "
                            f"got {got/3600:+g}h want {want/3600:+g}h")
    checked += 1
    stamp += 3600
print(f"offset vs America/Chicago: {checked} hourly samples 2026-2035, {mismatches} mismatches")

# --- transition dates derived from the rule --------------------------------
print("\nderived transitions:")
for year in range(2026, 2033):
    starts = mod.sunday_from(year, 3, 8)
    ends = mod.sunday_from(year, 11, 1)
    # zoneinfo's own view of the same year
    real = []
    stamp = utc_stamp(year, 1, 1)
    prev = zone_offset(stamp, chicago)
    while stamp < utc_stamp(year + 1, 1, 1):
        cur = zone_offset(stamp, chicago)
        if cur != prev:
            real.append(zone_local(stamp, chicago))
            prev = cur
        stamp += 3600
    check(f"{year} spring day", starts, real[0].day)
    check(f"{year} autumn day", ends, real[1].day)
    print(f"  {year}: Mar {starts:>2} and Nov {ends:>2}   "
          f"(tzdata: {real[0]:%b %d} and {real[1]:%b %d})")

# --- refresh times land on local wall clock hours, including across DST ----
print("\nrefresh schedule around the 2027 spring transition:")
stamp = utc_stamp(2027, 3, 13, 12)   # the day before
for _ in range(6):
    mod.clock.datetime = mod.time.localtime(stamp)
    delta = mod.time_diff()
    stamp += delta
    mod.clock.datetime = mod.time.localtime(stamp)
    local = mod.local_time(stamp)
    check(f"refresh at {local.tm_hour}:{local.tm_min:02d}", 
          (local.tm_hour in mod.REFRESH_HOURS, local.tm_min), (True, 0))
    print(f"  sleep {delta/3600:5.2f}h -> {local.tm_year}-{local.tm_mon:02d}-{local.tm_mday:02d} "
          f"{local.tm_hour:02d}:{local.tm_min:02d} local   {mod.greeting()}")

print("\nrefresh schedule around the 2027 autumn transition:")
stamp = utc_stamp(2027, 11, 6, 12)
for _ in range(6):
    mod.clock.datetime = mod.time.localtime(stamp)
    delta = mod.time_diff()
    stamp += delta
    mod.clock.datetime = mod.time.localtime(stamp)
    local = mod.local_time(stamp)
    check(f"refresh at {local.tm_hour}:{local.tm_min:02d}",
          (local.tm_hour in mod.REFRESH_HOURS, local.tm_min), (True, 0))
    print(f"  sleep {delta/3600:5.2f}h -> {local.tm_year}-{local.tm_mon:02d}-{local.tm_mday:02d} "
          f"{local.tm_hour:02d}:{local.tm_min:02d} local   {mod.greeting()}")

# --- midnight stays on the local clock across both transitions ---------------
for month, day in ((3, 13), (11, 6)):
    stamp = utc_stamp(2027, month, day, 12)
    seen = []
    for _ in range(12):
        mod.clock.datetime = mod.time.localtime(stamp)
        stamp += mod.next_wake()
        local = mod.local_time(stamp)
        seen.append(local.tm_hour)
        check(f"on the hour, {month}/{day}", (local.tm_min, local.tm_sec), (0, 0))
    first = seen.index(0)
    check(f"wakes from {month}/{day}", seen[first:first + 5], [0, 6, 12, 17, 21])

# --- greeting is total, and sensible at each refresh hour ------------------
print("\ngreeting at each refresh hour:")
for hour in mod.REFRESH_HOURS:
    stamp = mod.local_to_utc(utc_stamp(2026, 7, 1, hour))
    mod.clock.datetime = mod.time.localtime(stamp)
    print(f"  {hour:02d}:00 local -> {mod.greeting()}")
for hour in range(24):
    stamp = mod.local_to_utc(utc_stamp(2026, 7, 1, hour))
    mod.clock.datetime = mod.time.localtime(stamp)
    check(f"greeting at {hour}", mod.greeting() is not None, True)

# --- the greeting follows the schedule, not the drawing hour ----------------
# Checking the hour rather than the phrase keeps this independent of what the
# greeting lists say.

def greeting_hours_at(module, hours):
    """The hour greeting_hour() reports for a card drawn at each of hours."""
    got = []
    for hour in hours:
        stamp = module.local_to_utc(utc_stamp(2026, 7, 1, hour))
        module.clock.datetime = module.time.localtime(stamp)
        got.append(module.greeting_hour())
    return got

# Each card is greeted for the middle of its own interval: 06:00 to 12:00 reads
# at 09:00, and the 21:00 card reads at 01:30 the next morning.
check("greeting hours, default schedule",
      greeting_hours_at(mod, mod.REFRESH_HOURS), [9, 14, 19, 1])

os.environ["REFRESH_HOURS"] = "5,11,16,20"
shifted = load(-6, "US")
check("shifted REFRESH_HOURS parsed", shifted.REFRESH_HOURS, (5, 11, 16, 20))
# 05:00 hangs until 11:00, so it reads at 08:00 and greets the morning rather
# than the night it was drawn in.
check("greeting hours, shifted schedule",
      greeting_hours_at(shifted, shifted.REFRESH_HOURS), [8, 13, 18, 0])
print("\ngreeting hour tracks REFRESH_HOURS:")
print(f"  6,12,17,21 -> {greeting_hours_at(mod, mod.REFRESH_HOURS)}")
print(f"  5,11,16,20 -> {greeting_hours_at(shifted, shifted.REFRESH_HOURS)}")
del os.environ["REFRESH_HOURS"]

# --- a zone without daylight saving ----------------------------------------
mod = load(-7, "none")
print("\nTZ_OFFSET=-7 TZ_DST_RULE=none (Arizona):")
phoenix = ZoneInfo("America/Phoenix")
mismatches = 0
stamp = utc_stamp(2026, 1, 1)
while stamp < utc_stamp(2028, 1, 1):
    want = zone_offset(stamp, phoenix)
    if -7 * 3600 + mod.dst_offset(stamp) != want:
        mismatches += 1
    stamp += 3600
check("phoenix mismatches", mismatches, 0)
print(f"  matches America/Phoenix over 2026-2027: {mismatches} mismatches")

# --- the other rules, and offsets of part of an hour ------------------------
# Every quarter hour near a change, as well as hourly over ten years.
print("\nother zones, 2026-2035:")
for name, offset, rule in (
        ("Europe/London", 0, "EU"), ("Europe/Berlin", 1, "EU"), ("Europe/Helsinki", 2, "EU"),
        ("Atlantic/Azores", -1, "EU"), ("Australia/Sydney", 10, "AU"),
        ("Australia/Adelaide", "9:30", "AU"), ("Australia/Darwin", "9:30", "none"),
        ("Pacific/Auckland", 12, "NZ"),
        ("America/St_Johns", "-3:30", "US"), ("Asia/Kolkata", "5:30", "none"),
        ("Asia/Kathmandu", "5:45", "none")):
    mod = load(offset, rule)
    zone = ZoneInfo(name)
    mismatches = 0
    changes = []
    prev = None
    for stamp in range(utc_stamp(2026, 1, 1), utc_stamp(2036, 1, 1), 3600):
        want = zone_offset(stamp, zone)
        mismatches += mod.UTC_OFFSET + mod.dst_offset(stamp) != want
        if prev not in (None, want):
            changes.append(stamp)
        prev = want
    for change in changes:
        for stamp in range(change - 7200, change + 7200, 900):
            mismatches += mod.UTC_OFFSET + mod.dst_offset(stamp) != zone_offset(stamp, zone)
    check(f"{name} changes", len(changes), 0 if rule == "none" else 20)
    check(f"{name} mismatches", mismatches, 0)
    print(f"  {name}: {len(changes)} changes, {mismatches} mismatches")
    # Wakes over the first two changes, or any two days, land on the local hour
    # by the tz database, on a new date just after each midnight.
    for start in (changes[:2] or [utc_stamp(2026, 6, 1)]):
        stamp = start - 86400
        days = {zone_local(stamp, zone).date()}
        for _ in range(12):
            mod.clock.datetime = mod.time.localtime(stamp)
            stamp += mod.next_wake()
            local = zone_local(stamp, zone)
            check(f"{name} wakes on the hour", (local.minute, local.second), (0, 0))
            if local.date() not in days:
                check(f"{name} new date at {local}", local.hour <= 1, True)
                days.add(local.date())
            else:
                # The Azores have midnight twice when their clocks go back.
                check(f"{name} wake at {local}", local.hour in mod.REFRESH_HOURS + (0,), True)

mod = load("5:30", "none")
mod.clock.datetime = mod.time.localtime(utc_stamp(2026, 6, 1, 10))
check("status shows the half hour", mod.status_lines()[0][1], "2026-06-01 15:30  (UTC+5:30)")
mod = load("-3:30", "US")
mod.clock.datetime = mod.time.localtime(utc_stamp(2026, 6, 1, 10))
check("status, negative half hour", mod.status_lines()[0][1], "2026-06-01 07:30  (UTC-2:30)")

# --- a positive offset ------------------------------------------------------
mod = load(1, "none")
stamp = utc_stamp(2026, 6, 1, 10)
check("UTC+1 hour", mod.local_time(stamp).tm_hour, 11)
print(f"\nTZ_OFFSET=1 TZ_DST_RULE=none: 10:00 UTC -> {mod.local_time(stamp).tm_hour:02d}:00 local")

# --- a clock that has never been set -----------------------------------------
# Starts at 2000-01-01 00:00 UTC, which is 1999 in the Americas. An exception
# here would leave the board awake with no alarm set.
for offset, rule in [(offset, rule) for offset in range(-12, 15) for rule in ("US", "EU", "AU", "NZ")]:
    mod = load(offset, rule)
    for hour in (0, 13):
        mod.clock.datetime = mod.time.localtime(utc_stamp(2000, 1, 1, hour))
        try:
            check(f"unset clock sleeps, UTC{offset:+d}", 0 < mod.time_diff() <= 86400, True)
            mod.greetings()
            mod.status_lines()
        except OverflowError as error:
            check(f"unset clock, UTC{offset:+d} at {hour}", error, None)

print("\n" + ("FAILURES:\n  " + "\n  ".join(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
