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
        for k, want in (("YT_CLIENT_ID", "ends with .apps.googleusercontent.com"),
                        ("YT_CLIENT_SECRET", "starts with GOCSPX-"),
                        ("YT_REFRESH_TOKEN", "starts with 1//")):
            v = os.environ[k]
            good = {"YT_CLIENT_ID": v.strip().endswith(".apps.googleusercontent.com"),
                    "YT_CLIENT_SECRET": v.strip().startswith("GOCSPX-"),
                    "YT_REFRESH_TOKEN": v.strip().startswith("1//")}[k]
            notes = []
            if v != v.strip(): notes.append("has spaces or line breaks around it")
            if "=" in v: notes.append("contains '=' (maybe the name was pasted too)")
            if " " in v.strip(): notes.append("contains a space")
            import re
            odd = len(re.findall(r"[^A-Za-z0-9_\-/.]", v.strip()))
            if odd: notes.append(f"{odd} unusual characters inside")
            if k == "YT_CLIENT_ID": notes.append("starts " + v.strip()[:17])
            print(f"     {k}: length {len(v)}, {'looks right' if good else 'should ' + want}"
                  + ("; " + "; ".join(notes) if notes else ""))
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
def flash_models(client):
    names = [m.name for m in client.models.list() if "flash" in m.name and "generateContent" in (m.supported_actions or [])]
    return names

if not os.environ.get("GEMINI_API_KEY"):
    say("Gemini", False, "missing secret GEMINI_API_KEY")
else:
    try:
        from google import genai
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        print("     flash models:", ", ".join(flash_models(client))[:600])
        r = client.models.generate_content(
            model=os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash",
            contents="Reply with the single word OK.")
        say("Gemini", bool((r.text or "").strip()), "(model answered)")
    except Exception as e:
        if "503" in str(e) or "UNAVAILABLE" in str(e):
            say("Gemini", True, "(key accepted; the model was busy, the agent retries)")
        else:
          say("Gemini", False, type(e).__name__ + ": " + str(e)[:200])

sys.exit(0 if ok else 1)
