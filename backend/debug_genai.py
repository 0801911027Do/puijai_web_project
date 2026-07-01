import os
from dotenv import load_dotenv
load_dotenv()
from google import genai
client = genai.Client(api_key=os.getenv('GEMINI_API_KEY'))
print('API key present:', bool(os.getenv('GEMINI_API_KEY')))
print('client.models type:', type(client.models))
print('client.models members:', [a for a in dir(client.models) if not a.startswith('_')])
print('has generate_content:', hasattr(client.models, 'generate_content'))
print('has generate:', hasattr(client.models, 'generate'))
print('has create:', hasattr(client.models, 'create'))
print('has chat:', hasattr(client.models, 'chat'))
print('GenerateContentConfig exists:', hasattr(genai.types, 'GenerateContentConfig'))
