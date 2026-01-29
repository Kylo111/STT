import azure.cognitiveservices.speech as speechsdk
import time

class AzureWorker:
    def __init__(self, key, region, language="pl-PL"):
        self.speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
        self.speech_config.speech_recognition_language = language
        # Optimize for latency
        self.speech_config.set_property(speechsdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, "100")
        
        # Stream setup
        self.push_stream = speechsdk.audio.PushAudioInputStream()
        audio_config = speechsdk.audio.AudioConfig(stream=self.push_stream)
        
        self.recognizer = speechsdk.SpeechRecognizer(speech_config=self.speech_config, audio_config=audio_config)
        
        # Buffer
        self.recognized_text = []
        
        # Hooks
        self.recognizer.recognized.connect(self.on_recognized)
        # self.recognizer.recognizing.connect(self.on_recognizing) # Optional: intermediate results

    def on_recognized(self, evt):
        if evt.result.reason == speechsdk.ResultReason.RecognizedSpeech:
            print(f"DEBUG: Recognized: {evt.result.text}")
            self.recognized_text.append(evt.result.text)

    def start(self):
        print("DEBUG: Starting Azure Recognition")
        self.recognized_text = []
        self.recognizer.start_continuous_recognition_async()

    def stop_and_get_text(self):
        """
        Stops recognition and returns the full text.
        """
        print("DEBUG: Stopping Azure Recognition...")
        # Close stream to flush buffers
        self.push_stream.close()
        
        # Stop async
        stop_future = self.recognizer.stop_continuous_recognition_async()
        stop_future.get() # Wait for completion
        
        return " ".join(self.recognized_text)

    def write_audio(self, data):
        self.push_stream.write(data)
