"""Voice notes in the AI boxes: recording → transcript (Gemini is faked here; no quota used)."""
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from .factories import make_org

WAV = b"RIFF" + b"\x00" * 40  # content doesn't matter: the model call is mocked


def clip(content_type="audio/wav", data=WAV):
    return {"audio": SimpleUploadedFile("voice-note.wav", data, content_type=content_type)}


@override_settings(GEMINI_API_KEY="test-key")
class VoiceTests(TestCase):
    def setUp(self):
        cache.clear()

    @mock.patch("ai.voice.transcribe_audio", return_value="I'm free Saturday morning near Petone")
    def test_transcribes_a_recording(self, fake):
        r = self.client.post("/api/ai/transcribe", clip())
        self.assertEqual(r.json(), {"text": "I'm free Saturday morning near Petone"})
        self.assertEqual(fake.call_args.args[1], "audio/wav")

    def test_rejects_other_formats_and_missing_audio(self):
        self.assertEqual(self.client.post("/api/ai/transcribe", clip("video/mp4")).status_code, 400)
        self.assertEqual(self.client.post("/api/ai/transcribe", {}).status_code, 400)
        self.assertEqual(self.client.get("/api/ai/transcribe").status_code, 405)

    @mock.patch("ai.voice.transcribe_audio", side_effect=RuntimeError("quota"))
    def test_model_failure_is_a_friendly_error(self, _):
        r = self.client.post("/api/ai/transcribe", clip())
        self.assertEqual(r.status_code, 502)
        self.assertIn("type instead", r.json()["error"])

    @mock.patch("ai.voice.transcribe_audio", return_value="")
    def test_silence(self, _):
        self.assertEqual(self.client.post("/api/ai/transcribe", clip()).status_code, 422)

    @mock.patch("ai.voice.transcribe_audio", return_value="hello there")
    def test_rate_limited(self, _):
        for _ in range(20):
            self.assertEqual(self.client.post("/api/ai/transcribe", clip()).status_code, 200)
        self.assertEqual(self.client.post("/api/ai/transcribe", clip()).status_code, 429)

    def test_mic_buttons_on_both_ai_boxes(self):
        self.assertContains(self.client.get("/"), 'data-voice-for="ai-q" data-voice-mode="server"')
        self.assertContains(self.client.get("/search/"), 'data-voice-for="ai-q2"')
        org = make_org()
        self.client.force_login(org.owner)
        self.assertContains(self.client.get("/org/opportunities/new/"), 'data-voice-for="ai-note"')

    @override_settings(GEMINI_API_KEY="")
    def test_without_gemini_the_browser_dictates(self):
        self.assertContains(self.client.get("/"), 'data-voice-mode="browser"')
        r = self.client.post("/api/ai/transcribe", clip())
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["fallback"], "browser")
