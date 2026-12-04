from django.utils import timezone

# strftime's "%-d"/"%-I" (no leading zero) only work on Linux/macOS, so build those parts by hand.


def hour12(t):
    """Hour on a 12-hour clock without a leading zero: 1..12."""
    return t.hour % 12 or 12


def short_day(d):
    """Sat 6 Dec."""
    return f"{d:%a} {d.day} {d:%b}"


def nice_time(dt):
    """10am, 2:30pm (NZ local)."""
    t = timezone.localtime(dt)
    return (f"{hour12(t)}" if t.minute == 0 else f"{hour12(t)}:{t:%M}") + t.strftime("%p").lower()


def nice_range(start, end):
    s = timezone.localtime(start)
    return f"{short_day(s)}, {nice_time(start)}–{nice_time(end)}"
