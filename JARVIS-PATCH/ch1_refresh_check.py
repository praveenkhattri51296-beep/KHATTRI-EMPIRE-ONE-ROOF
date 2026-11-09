"""Local read-only OAuth refresh and channel check. Never uploads or prints credentials."""
import sys
from pathlib import Path

SCOPES = ['https://www.googleapis.com/auth/youtube.readonly',
          'https://www.googleapis.com/auth/youtube.upload']

def check(path, credentials_class, request_factory, session_class):
    try:
        creds = credentials_class.from_authorized_user_file(str(path), SCOPES)
        if not creds.refresh_token:
            return 'MISSING_REFRESH_TOKEN', []
        creds.refresh(request_factory())
        response = session_class(creds).get(
            'https://www.googleapis.com/youtube/v3/channels',
            params={'part': 'snippet', 'mine': 'true'}, timeout=20)
        response.raise_for_status()
        items = response.json().get('items', [])
        channels = [(x['id'], x['snippet']['title']) for x in items]
        return ('OK' if channels else 'NO_CHANNEL'), channels
    except Exception as exc:
        # Avoid exception text: network libraries can contain URLs or credentials.
        return 'ERROR_' + type(exc).__name__, []

def main():
    try:
        from tkinter import Tk, filedialog
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request, AuthorizedSession
        root = Tk()
        root.withdraw()
        file = filedialog.askopenfilename(
            title='Select CH1 token JSON (not client JSON)',
            initialdir=str(Path.home() / 'JARVIS-OAUTH'),
            filetypes=[('JSON', '*.json')])
        root.destroy()
        if not file:
            print('CANCELLED: no changes')
            return
        status, channels = check(file, Credentials, Request, AuthorizedSession)
        print('Refresh and read-only check:', status)
        for channel_id, title in channels:
            print('Channel:', title)
            print('Channel ID:', channel_id)
        print('No upload. Upload permission not proven. Token file not changed.')
    except Exception as exc:
        print('Setup error type:', type(exc).__name__)
        sys.exit(1)

if __name__ == '__main__':
    main()
