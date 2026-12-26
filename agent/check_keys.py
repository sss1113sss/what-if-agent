"""Checks the four secrets without uploading or publishing anything.
Prints only OK or an error message, never a key."""
import json, os, sys, urllib.request

ok = True

def say(name, good, note=""):
    global ok
    ok &= good
    print(f"{'OK  ' if good else 'FAIL'} {name} {note}")

# YouTube: trade the refresh token for an access token, then read its scope.
missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not os.environ.get(k)]
if missing:
    say("YouTube", False, "missing secrets: " + ", ".join(missing))
else:
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        c = Credentials(token=None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                        client_id=os.environ["YT_CLIENT_ID"],
                        client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
        c.refresh(Request())
        info = json.load(urllib.request.urlopen(
            "https://www.googleapis.com/oauth2/v3/tokeninfo?access_token=" + c.token))
        scope = info.get("scope", "")
        say("YouTube", "youtube.upload" in scope, "(token refreshed; upload permission " +
            ("granted)" if "youtube.upload" in scope else "MISSING)"))
    except Exception as e:
        say("YouTube", False, type(e).__name__ + ": " + str(e)[:200])

# Gemini: one tiny request.
if not os.environ.get("GEMINI_API_KEY"):
    say("Gemini", False, "missing secret GEMINI_API_KEY")
else:
    try:
        from google import genai
        r = genai.Client(api_key=os.environ["GEMINI_API_KEY"]).models.generate_content(
            model=os.environ.get("GEMINI_MODEL") or "gemini-flash-latest",
            contents="Reply with the single word OK.")
        say("Gemini", bool((r.text or "").strip()), "(model answered)")
    except Exception as e:
        say("Gemini", False, type(e).__name__ + ": " + str(e)[:200])

sys.exit(0 if ok else 1)
