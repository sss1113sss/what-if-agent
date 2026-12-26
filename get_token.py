"""Run ONCE on your own computer to get the key for uploading to the channel.

  pip install google-auth-oauthlib
  python get_token.py

A browser opens: sign in to the Google account of the NEW channel and pick that channel.
The script prints three values for GitHub Secrets.
"""
from google_auth_oauthlib.flow import InstalledAppFlow

flow = InstalledAppFlow.from_client_secrets_file(
    "client_secret.json", ["https://www.googleapis.com/auth/youtube.upload"])
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

# Make sure the token really works before you copy it.
from google.auth.transport.requests import Request
creds.refresh(Request())

print("\nAll good. Add three secrets in GitHub -> Settings -> Secrets and variables -> Actions.")
print("Copy ONLY the line under each name (no spaces, no name, no '=').\n")
for name, value in (("YT_CLIENT_ID", creds.client_id),
                    ("YT_CLIENT_SECRET", creds.client_secret),
                    ("YT_REFRESH_TOKEN", creds.refresh_token)):
    print(name)
    print(value)
    print()
with open("youtube_secrets.txt", "w") as f:
    for name, value in (("YT_CLIENT_ID", creds.client_id),
                        ("YT_CLIENT_SECRET", creds.client_secret),
                        ("YT_REFRESH_TOKEN", creds.refresh_token)):
        f.write(f"{name}\n{value}\n\n")
print("The same is saved in youtube_secrets.txt next to this script. Delete that file after you paste.")
