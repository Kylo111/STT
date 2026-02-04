import openai
import google.generativeai as genai
import requests

class LLMHandler:
    def __init__(self):
        pass

    def fetch_models(self, provider, api_key):
        if not api_key:
            return ["Brak Klucza API"]
        
        if provider == "openrouter":
            try:
                # OpenRouter models endpoint
                response = requests.get(
                    "https://openrouter.ai/api/v1/models",
                    headers={"Authorization": f"Bearer {api_key}"}
                )
                if response.status_code == 200:
                    data = response.json()
                    # Sort models by ID
                    models = [model['id'] for model in data.get('data', [])]
                    models.sort()
                    return models
                else:
                    return [f"Error: {response.status_code}"]
            except Exception as e:
                return [f"Error: {str(e)}"]
                
        elif provider == "google":
            try:
                genai.configure(api_key=api_key)
                models = []
                for m in genai.list_models():
                    if 'generateContent' in m.supported_generation_methods:
                        models.append(m.name.replace('models/', ''))
                models.sort()
                return models
            except Exception as e:
                return [f"Error: {str(e)}"]
        
        return []

    def process_text(self, text, provider, api_key, model, system_prompt):
        if not text:
            return ""
        
        if not api_key:
             return f"Error: Brak klucza API dla {provider}"

        if provider == "openrouter":
            try:
                client = openai.OpenAI(
                    base_url="https://openrouter.ai/api/v1",
                    api_key=api_key,
                )
                
                messages = []
                if system_prompt:
                    messages.append({"role": "system", "content": system_prompt})
                
                messages.append({"role": "user", "content": text})
                
                # Check if model is selected
                if not model:
                     model = "openai/gpt-3.5-turbo" # Fallback

                completion = client.chat.completions.create(
                    model=model,
                    messages=messages,
                )
                return completion.choices[0].message.content
            except Exception as e:
                print(f"OpenRouter Error: {e}")
                return f"LLM Error: {str(e)}"

        elif provider == "google":
            try:
                genai.configure(api_key=api_key)
                
                if not model:
                    model = "gemini-pro"

                # Setup model with system instruction if available in SDK, else pass context
                # For safety/compat with various versions:
                try:
                    model_instance = genai.GenerativeModel(model, system_instruction=system_prompt)
                except TypeError:
                    # Fallback for older SDKs or models not supporting it
                    model_instance = genai.GenerativeModel(model)
                    if system_prompt:
                        text = f"System Instruction: {system_prompt}\n\nUser Message: {text}"
                
                response = model_instance.generate_content(text)
                return response.text
            except Exception as e:
                print(f"Google Error: {e}")
                return f"LLM Error: {str(e)}"
        
        return text
