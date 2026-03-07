import time
import io
import wave
import os


class GeminiSTTWorker:
    """Speech-to-text worker using Google Gemini multimodal API (new google-genai SDK)."""

    TRANSCRIPTION_PROMPT = (
        "Przepisz wypowiedź z audio na poprawny, naturalny tekst po polsku.\n\n"
        "Zasady:\n"
        "- Nie twórz transkrypcji dosłownej.\n"
        "- Zachowaj sens wypowiedzi, ale popraw gramatykę, składnię i interpunkcję.\n"
        "- Usuń pauzy, zawahania, powtórzenia, zająknięcia i słowa-wypełniacze.\n"
        "- Nie dziel zdań tylko dlatego, że w nagraniu była pauza.\n"
        "- Stawiaj kropki i wielkie litery tylko tam, gdzie wynikają z sensu wypowiedzi.\n"
        "- Nie dopowiadaj informacji, których nie ma w audio.\n"
        "- Jeśli fragment jest niepewny, wpisz [niezrozumiałe].\n\n"
        "Zwróć tylko finalny, przeredagowany tekst."
    )

    def __init__(self, api_key, model="gemini-2.5-flash", user_prompt="",
                 grounding_enabled: bool = False,
                 thinking_enabled: bool = False,
                 thinking_level: str = ""):
        from google import genai
        from google.genai import types
        self._genai = genai
        self._types = types
        self._api_key = api_key
        self._model_name = model
        self._user_prompt = user_prompt
        self._grounding_enabled = grounding_enabled
        self._thinking_enabled = thinking_enabled
        self._thinking_level = thinking_level
        self._audio_buffer = bytearray()

        self._client = genai.Client(api_key=api_key)

    def start(self):
        print("DEBUG: Starting Gemini STT Recording (buffering)")
        self._audio_buffer = bytearray()

    def write_audio(self, data):
        self._audio_buffer.extend(data)

    def stop_and_get_text(self):
        if not self._audio_buffer:
            print("DEBUG: Gemini STT — pusty bufor audio.")
            return ""

        print(f"DEBUG: Gemini STT — bufor: {len(self._audio_buffer)} bajtów")

        try:
            types = self._types

            # Create WAV in memory instead of disk (MUCH FASTER)
            wav_io = io.BytesIO()
            with wave.open(wav_io, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(bytes(self._audio_buffer))

            wav_data = wav_io.getvalue()

            # Build the prompt
            prompt_to_send = self.TRANSCRIPTION_PROMPT
            if self._user_prompt:
                prompt_to_send += f"\n\nDodatkowa instrukcja od użytkownika:\n{self._user_prompt}"

            # Build config
            config_kwargs = {}

            # Google Grounding (Search)
            if self._grounding_enabled:
                config_kwargs['tools'] = [types.Tool(google_search=types.GoogleSearch())]

            # Thinking config
            if self._thinking_enabled and self._thinking_level:
                level_str = self._thinking_level.upper()
                try:
                    level_enum = types.ThinkingLevel[level_str]
                    config_kwargs['thinking_config'] = types.ThinkingConfig(
                        thinking_level=level_enum
                    )
                    print(f"DEBUG: Thinking enabled, level: {level_str}")
                except (KeyError, ValueError) as e:
                    print(f"OSTRZEŻENIE: Nieznany thinking_level '{self._thinking_level}': {e}. Pomijam thinking.")

            config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None

            # Send audio bytes directly to Gemini
            response = self._client.models.generate_content(
                model=self._model_name,
                contents=[
                    types.Part.from_bytes(data=wav_data, mime_type="audio/wav"),
                    prompt_to_send
                ],
                config=config
            )

            result = response.text.strip() if response.text else ""
            print(f"DEBUG: Gemini STT result: {result}")
            return result

        except Exception as e:
            print(f"BŁĄD: Gemini STT: {e}")
            import traceback
            traceback.print_exc()
            return ""
