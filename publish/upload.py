"""One-off upload of the Golden Acres trailer to this channel (YouTube Data API)."""
import json, os, sys, time
from pathlib import Path
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

HERE = Path(__file__).parent
if (HERE / "result.json").exists():
    print("already published:", (HERE / "result.json").read_text()); sys.exit(0)
raw = os.getenv("YT_TOKEN_JSON")
if raw:
    info = json.loads(raw)
else:
    info = {"client_id": os.environ["YT_CLIENT_ID"], "client_secret": os.environ["YT_CLIENT_SECRET"],
            "refresh_token": os.environ["YT_REFRESH_TOKEN"], "token_uri": "https://oauth2.googleapis.com/token"}
creds = Credentials.from_authorized_user_info(info, ["https://www.googleapis.com/auth/youtube.upload"])
creds.refresh(Request())
yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
meta = json.loads((HERE / "meta.json").read_text(encoding="utf-8"))
body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"], "categoryId": "20",
                    "defaultLanguage": meta["lang"], "defaultAudioLanguage": meta["lang"]},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}}
req = yt.videos().insert(part="snippet,status", body=body,
                         media_body=MediaFileUpload(str(HERE / "final.mp4"), mimetype="video/mp4", chunksize=8 << 20, resumable=True))
resp, tries = None, 0
while resp is None:
    try:
        st, resp = req.next_chunk()
        if st: print(f"  {int(st.progress() * 100)}%")
    except HttpError as e:
        if e.resp.status in (500, 502, 503, 504) and tries < 5:
            tries += 1; time.sleep(2 ** tries); continue
        raise
vid = resp["id"]
print("published:", vid)
(HERE / "result.json").write_text(json.dumps({"id": vid, "url": f"https://youtube.com/shorts/{vid}", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
