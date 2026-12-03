from django.utils import timezone


def nice_time(dt):
    """10am, 2:30pm (NZ local)."""
    t = timezone.localtime(dt)
    return (f"{t:%-I}" if t.minute == 0 else f"{t:%-I:%M}") + t.strftime("%p").lower()


def nice_range(start, end):
    s = timezone.localtime(start)
    return f"{s:%a %-d %b}, {nice_time(start)}–{nice_time(end)}"
