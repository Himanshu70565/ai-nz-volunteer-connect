from django.conf import settings


def _asset_version():
    import os
    try:
        return str(int(max(os.path.getmtime(settings.BASE_DIR / "static" / p) for p in ("css/app.css", "js/app.js"))))
    except OSError:
        return "1"


def site(request):
    from . import nz_places

    ctx = {"brand": settings.BRAND, "debug": settings.DEBUG, "nz_place_names": [p[0] for p in nz_places.PLACES], "asset_v": _asset_version(),
           "voice_ai": bool(settings.GEMINI_API_KEY)}  # voice notes are transcribed by Gemini; otherwise the browser's own dictation
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        ctx["unread_count"] = user.notifications.filter(read_at__isnull=True).count()
    return ctx
