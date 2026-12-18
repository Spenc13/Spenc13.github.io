"""Google Drive: one folder per rep, one master folder for the manager.

Approved breakdowns (Word + PDF) are uploaded to the rep's folder, and copies go into the
master folder. The app signs in with the narrow "drive.file" permission, which only lets it
see and change files it created itself, so it never depends on editing files made by hand:
every upload is a new file, and folders are ones the app made.

Off by default (google_drive.enabled). Setup: README, "Google Drive".
"""
from __future__ import annotations

import json
import logging
import mimetypes
from pathlib import Path

from .config import APP_DIR, get

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
FOLDER = "application/vnd.google-apps.folder"


def enabled(cfg: dict) -> bool:
    return bool(get(cfg, "google_drive.enabled", False))


def _path(cfg: dict, key: str, default: str) -> Path:
    p = Path(get(cfg, key, default) or default)
    return p if p.is_absolute() else APP_DIR / p


def service(cfg: dict, interactive: bool = True):
    """An authorized Drive v3 service. Opens the browser to sign in the first time."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    token = _path(cfg, "google_drive.token_file", ".google-token.json")
    secrets = _path(cfg, "google_drive.client_secrets", "google-client-secret.json")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError("Google Drive isn't connected yet")
        if not secrets.exists():
            raise RuntimeError(f"Missing {secrets.name} (see README, Google Drive)")
        creds = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES).run_local_server(port=0)
    token.write_text(creds.to_json(), encoding="utf-8")
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace("'", "\\'")


def ensure_folder(svc, name: str, parent: str | None = None) -> str:
    """Find a folder this app created (drive.file only sees those), or create it."""
    q = f"name = '{_q(name)}' and mimeType = '{FOLDER}' and trashed = false"
    if parent:
        q += f" and '{parent}' in parents"
    found = svc.files().list(q=q, fields="files(id,name)", pageSize=5).execute().get("files", [])
    if found:
        return found[0]["id"]
    body = {"name": name, "mimeType": FOLDER}
    if parent:
        body["parents"] = [parent]
    return svc.files().create(body=body, fields="id").execute()["id"]


def upload(svc, path: Path, folder_id: str) -> dict:
    from googleapiclient.http import MediaFileUpload

    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    media = MediaFileUpload(str(path), mimetype=mime, resumable=False)
    return svc.files().create(body={"name": path.name, "parents": [folder_id]}, media_body=media,
                              fields="id,name,webViewLink").execute()


def folder_names(cfg: dict, rep: str) -> tuple[str, str, str]:
    root = get(cfg, "google_drive.root_folder", "Live Sales Coach") or "Live Sales Coach"
    master = get(cfg, "google_drive.master_folder", "Manager - All Breakdowns") or "Manager - All Breakdowns"
    rep_f = (get(cfg, "google_drive.rep_folder", "{rep} - Breakdowns") or "{rep} - Breakdowns").replace("{rep}", rep or "Rep")
    return root, master, rep_f


def publish(cfg: dict, rep: str, files: list[Path], svc=None) -> dict:
    """Upload each file to the rep's folder and a copy to the master folder. New files only."""
    if not enabled(cfg):
        return {"uploaded": False, "reason": "Google Drive is off (google_drive.enabled)"}
    svc = svc or service(cfg)
    root, master, rep_f = folder_names(cfg, rep)
    root_id = ensure_folder(svc, root)
    rep_id = ensure_folder(svc, rep_f, root_id)
    master_id = ensure_folder(svc, master, root_id)
    out = {"uploaded": True, "rep_folder": rep_f, "master_folder": master, "files": []}
    for p in files:
        a = upload(svc, Path(p), rep_id)
        b = upload(svc, Path(p), master_id)
        out["files"].append({"name": Path(p).name, "rep": a.get("webViewLink") or a.get("id"),
                             "master": b.get("webViewLink") or b.get("id")})
    return out


def status(cfg: dict) -> dict:
    if not enabled(cfg):
        return {"enabled": False, "connected": False}
    token = _path(cfg, "google_drive.token_file", ".google-token.json")
    try:
        connected = token.exists() and bool(json.loads(token.read_text(encoding="utf-8")).get("refresh_token"))
    except (OSError, ValueError):
        connected = False
    return {"enabled": True, "connected": connected}
