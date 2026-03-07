import time
import io
import wave
import os

class GeminiSTTWorker:
    """Speech-to-text worker using Google Gemini multimodal API."""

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

    def __init__(self, api_key, model="gemini-2.5-flash", user_prompt="", grounding_enabled: bool = False):
        import google.generativeai as genai
        self._genai = genai
        self._api_key = api_key
        self._model_name = model
        self._user_prompt = user_prompt
        self._grounding_enabled = grounding_enabled
        self._audio_buffer = bytearray()

        genai.configure(api_key=api_key)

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
            # Create WAV in memory instead of disk (MUCH FASTER)
            wav_io = io.BytesIO()
            with wave.open(wav_io, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(bytes(self._audio_buffer))
            
            wav_data = wav_io.getvalue()
            
            # Restore the high-quality transcription prompt
            prompt_to_send = self.TRANSCRIPTION_PROMPT
            if self._user_prompt:
                prompt_to_send += f"\n\nDodatkowa instrukcja od użytkownika:\n{self._user_prompt}"
                
            tools = [{"google_search": {}}] if self._grounding_enabled else None
            model = self._genai.GenerativeModel(
                model_name=self._model_name,
                tools=tools
            )

            # Optimization: Send bytes directly to Gemini without using File API (upload_file)
            # This skips the slow upload/indexing step on Google servers which took 5-8 seconds.
            response = model.generate_content([
                {
                    "mime_type": "audio/wav",
                    "data": wav_data
                },
                prompt_to_send
            ])

            result = response.text.strip() if response.text else ""
            print(f"DEBUG: Gemini STT result: {result}")
            return result

        except Exception as e:
            print(f"BŁĄD: Gemini STT: {e}")
            import traceback
            traceback.print_exc()
            return ""
