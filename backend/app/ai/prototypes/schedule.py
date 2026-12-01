"""When a camera's restricted-area rules (entry, loitering) are on."""

from datetime import datetime, time, timedelta


def _parse(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def is_active(now: datetime, enabled: bool, start: str, end: str, days: str) -> bool:
    """`days` holds the weekdays the window *starts* on ("0" = Monday), so
    Friday 18:00-08:00 also covers early Saturday. start == end is all day."""
    if not enabled:
        return True
    begin, finish, clock = _parse(start), _parse(end), now.time()
    today, yesterday = str(now.weekday()), str((now - timedelta(days=1)).weekday())
    if begin < finish:
        return today in days and begin <= clock < finish
    if begin == finish:
        return today in days
    return (today in days and clock >= begin) or (yesterday in days and clock < finish)
