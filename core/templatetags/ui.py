from django import template
from django.utils import timezone

from core.timefmt import nice_range as _nice_range, nice_time as _nice_time

register = template.Library()


@register.filter
def nice_time(dt):
    return _nice_time(dt) if dt else ""


@register.filter
def nice_range(shift):
    return _nice_range(shift.start_datetime, shift.end_datetime) if shift else ""


@register.filter
def filled_pct(opp_or_shift):
    req = getattr(opp_or_shift, "required_volunteers", 0) or 0
    conf = getattr(opp_or_shift, "confirmed_volunteers", None)
    if conf is None:
        conf = getattr(opp_or_shift, "confirmed_count", 0)
    return min(100, round(100 * conf / req)) if req else 0


@register.filter
def get(d, key):
    return d.get(key) if hasattr(d, "get") else None


@register.filter
def local(dt):
    return timezone.localtime(dt) if dt else None


@register.simple_tag
def places_label(n):
    if n == 0:
        return "Fully booked"
    return f"{n} place{'s' if n != 1 else ''} left"
