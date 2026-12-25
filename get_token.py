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
print("\nCopy into GitHub -> Settings -> Secrets and variables -> Actions:\n")
print("YT_CLIENT_ID     =", creds.client_id)
print("YT_CLIENT_SECRET =", creds.client_secret)
print("YT_REFRESH_TOKEN =", creds.refresh_token)
