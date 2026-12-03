"""Gemini adapter (server-side only; the key never reaches the browser).

Uses Google's official GenAI SDK with structured output, so the model returns
JSON matching `SearchCriteria`. The model only *interprets* the request; it
never sees or invents listings.
"""
import json
import logging

from django.conf import settings

from .schema import SearchCriteria

log = logging.getLogger("ai")

SYSTEM = """You turn a volunteer's message into search filters for a volunteering marketplace in Aotearoa New Zealand.
Rules:
- Today is {today} ({weekday}); the current time is {now} in Pacific/Auckland. Resolve relative dates ("tomorrow", "this weekend", "next Monday", "next week") to exact YYYY-MM-DD dates in that timezone.
- "This weekend" = the coming Saturday and Sunday. "Weekends" in general = weekdays [5, 6] with no dates.
- start_time is when they can start; end_time is when they must finish. Use 24h HH:MM. "Morning" ≈ 06:00–12:30, "afternoon" ≈ 12:00–17:30, "evening" ≈ 17:00–23:00. A duration alone ("three hours") is not a time window.
- categories must come ONLY from this list of slugs: {categories}
- Put specific skills (e.g. "web development", "first aid") in skills. Put other specific things (e.g. "beach", "kids") in keywords.
- "near me" → location.use_my_location = true. A named place → location.city. Only set radius_km if they gave a distance or asked for something closer.
- This may be a follow-up in a conversation. PREVIOUS FILTERS are given; return the COMPLETE updated filters: keep what still applies, change what the new message changes ("only weekends", "within 5 km", "something closer" = halve the radius, default 20 km).
- Only set follow_up_question if the request is too vague to search at all (e.g. "help"). Never ask about things they can refine later.
- Never invent opportunities, organisations, prices or availability.
- summary: one short, warm sentence restating what you'll search for."""


def configured():
    return bool(settings.GEMINI_API_KEY)


def interpret(message, previous: SearchCriteria | None, history, now, categories) -> SearchCriteria:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    convo = "\n".join(f"{role.upper()}: {text}" for role, text in history[-6:])
    prompt = (f"PREVIOUS FILTERS: {previous.model_dump_json() if previous else 'none'}\n"
              f"CONVERSATION SO FAR:\n{convo or '(new search)'}\n\nNEW MESSAGE: {message}")
    resp = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM.format(today=now.date().isoformat(), weekday=now.strftime("%A"), now=now.strftime("%H:%M"),
                                             categories=", ".join(f"{c.slug} ({c.name})" for c in categories)),
            response_mime_type="application/json",
            response_schema=SearchCriteria,
            temperature=0.1,
        ),
    )
    if isinstance(resp.parsed, SearchCriteria):
        return resp.parsed
    return SearchCriteria.model_validate(json.loads(resp.text))  # raises if it doesn't match the schema
