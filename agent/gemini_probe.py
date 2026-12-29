"""Which Gemini models answer on this key, with and without Google Search. Prints status only."""
import os
from google import genai
from google.genai import types
c = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
for m in ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"]:
    for search in (False, True):
        cfg = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())] if search else None)
        try:
            r = c.models.generate_content(model=m, contents="Reply OK.", config=cfg)
            res = "OK" if (r.text or "").strip() else "empty"
        except Exception as e:
            s = str(e); res = s[:90]
        print(f"{m:24} search={search!s:5} {res}")
