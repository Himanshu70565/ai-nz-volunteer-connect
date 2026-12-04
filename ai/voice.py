"""Voice input for the AI boxes: a short recording → text, transcribed by Gemini.

The browser records, converts the clip to 16 kHz mono WAV (a format Gemini always
accepts) and posts it here. We only return the words; what to do with them is up to
the normal search / listing-writer flow, which the browser then submits.
"""
import logging

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from . import gemini

log = logging.getLogger("ai")

MAX_BYTES = 4 * 1024 * 1024  # ~2 minutes of 16 kHz mono WAV; the browser stops at 60 s
LIMIT, WINDOW = 20, 600  # transcriptions per visitor per 10 minutes (each one uses Gemini quota)

PROMPT = """Transcribe this voice note exactly as spoken. It is from someone in Aotearoa New Zealand using a volunteering website.
Keep New Zealand place names and te reo Māori words spelled correctly (e.g. Pōneke, Ōtautahi, Petone, kaitiaki).
Write numbers, times and dates as digits (e.g. "6 people", "9am", "Saturday 14 December").
Return only the transcript, with no notes or quotation marks. If there is no speech, return an empty string."""


def _over_limit(request):
    who = request.user.pk if request.user.is_authenticated else request.META.get("REMOTE_ADDR", "anon")
    key = f"voice:{who}"
    n = cache.get(key, 0)
    if n >= LIMIT:
        return True
    cache.set(key, n + 1, WINDOW)
    return False


def transcribe_audio(data: bytes, mime_type: str) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    resp = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=[PROMPT, types.Part.from_bytes(data=data, mime_type=mime_type)],
        config=types.GenerateContentConfig(temperature=0),
    )
    return (resp.text or "").strip().strip('"').strip()


@require_POST
def transcribe(request):
    """POST /api/ai/transcribe (multipart, field "audio": audio/wav) → {"text": "..."}"""
    if not gemini.configured():
        return JsonResponse({"error": "Voice transcription needs a Gemini API key.", "fallback": "browser"}, status=503)
    audio = request.FILES.get("audio")
    if not audio:
        return JsonResponse({"error": "No recording received."}, status=400)
    if audio.size > MAX_BYTES:
        return JsonResponse({"error": "That recording is too long. Please keep it under a minute."}, status=400)
    if audio.content_type not in ("audio/wav", "audio/x-wav"):
        return JsonResponse({"error": "Unsupported audio format."}, status=400)
    if _over_limit(request):
        return JsonResponse({"error": "That's a lot of voice notes! Please wait a few minutes, or type instead."}, status=429)
    try:
        text = transcribe_audio(audio.read(), "audio/wav")
    except Exception:  # network, quota or model error: the person can still type
        log.exception("Voice transcription failed")
        return JsonResponse({"error": "We couldn't transcribe that just now. Please try again or type instead.", "fallback": "browser"}, status=502)
    if not text:
        return JsonResponse({"error": "We didn't catch any words. Try again a little closer to the microphone."}, status=422)
    return JsonResponse({"text": text[:1500]})
