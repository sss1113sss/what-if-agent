"""Uploads to YouTube as PRIVATE. The agent never makes a video public: the owner does that in YouTube Studio."""
import os



def youtube():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = Credentials(token=None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def ready():
    return all(os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))


def upload(path, title, description, tags, privacy="private"):
    """privacy="public" only from the workflow "Publish the checked Short", which the owner runs by hand."""
    from googleapiclient.http import MediaFileUpload
    body = {
        "snippet": {"title": title[:100], "description": description[:4900], "tags": tags[:15],
                    "categoryId": "27", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    if os.environ.get("SYNTHETIC_LABEL") == "1":      # YouTube's "altered or synthetic content" label
        body["status"]["containsSyntheticMedia"] = True
    req = youtube().videos().insert(part="snippet,status", body=body,
                                    media_body=MediaFileUpload(path, mimetype="video/mp4",
                                                               chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return resp["id"]


def set_thumbnail(video_id, png):
    from googleapiclient.http import MediaFileUpload
    try:
        youtube().thumbnails().set(videoId=video_id, media_body=MediaFileUpload(png, mimetype="image/png")).execute()
        return True
    except Exception as e:
        print("Обложку загрузить не удалось (нужно подтвердить канал по телефону: youtube.com/verify):", repr(e)[:200])
        return False
