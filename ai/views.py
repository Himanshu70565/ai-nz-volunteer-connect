import json

from django.http import JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from opportunities.views import EXAMPLE_PROMPTS

from . import gemini
from .service import SESSION_KEY, run


def search_page(request):
    """Conversational search. Works without JS too: the form posts here."""
    result, message = None, ""
    if request.method == "POST" or request.GET.get("q"):
        message = request.POST.get("q") or request.GET.get("q", "")
        if request.GET.get("new"):
            request.session.pop(SESSION_KEY, None)
        result, state = run(message, request.session.get(SESSION_KEY, {}), request.session.get("location"))
        request.session[SESSION_KEY] = state
    return render(request, "ai/search.html", {
        "result": result, "message": message, "examples": EXAMPLE_PROMPTS, "ai_live": gemini.configured(),
        "history": request.session.get(SESSION_KEY, {}).get("history", []),
    })


@require_POST
def search_api(request):
    """POST /api/ai/search  {"message": "...", "new": false} → interpreted filters + real results."""
    try:
        body = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    message = (body.get("message") or "").strip()
    if not message:
        return JsonResponse({"error": "message is required"}, status=400)
    if body.get("new"):
        request.session.pop(SESSION_KEY, None)
    result, state = run(message, request.session.get(SESSION_KEY, {}), request.session.get("location"))
    request.session[SESSION_KEY] = state
    return JsonResponse({
        "reply": result.reply,
        "engine": result.engine,
        "follow_up": result.follow_up,
        "needs_location": result.needs_location,
        "criteria": result.criteria.model_dump() if result.criteria else None,
        "filters": result.chips,
        "suggestions": [{"label": l, "prompt": p} for l, p in result.suggestions],
        "results": [{
            "id": o.pk, "title": o.title, "organisation": o.organisation.name, "url": o.get_absolute_url(),
            "available_positions": o.available_positions, "distance_km": round(o.distance_km, 1) if getattr(o, "distance_km", None) is not None else None,
            "city": o.city, "next_start": o.next_start.isoformat() if o.next_start else None, "reasons": o.reasons,
        } for o in result.opportunities],
        "html": render_to_string("ai/_result.html", {"result": result}, request=request),
    })
