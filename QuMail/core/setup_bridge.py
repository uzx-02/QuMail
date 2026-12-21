"""Window-scoped onboarding operations. No arbitrary paths or URLs from the renderer."""
import secrets
import threading
import time
import webbrowser

import webview

from core import config, group_setup as setup

GOOGLE_PAGES = {
    "manage": "https://myaccount.google.com/permissions",  # (unverified)
    "project": "https://console.cloud.google.com/projectcreate",  # (unverified)
    "gmail": "https://console.cloud.google.com/apis/enableflow%3Bapiid%3Dgmail.googleapis.com",  # (unverified)
    "branding": "https://console.developers.google.com/auth/branding",  # (unverified)
    "audience": "https://console.developers.google.com/auth/audience",  # (unverified)
    "permissions": "https://console.developers.google.com/auth/scopes",  # (unverified)
    "clients": "https://console.developers.google.com/auth/clients",  # (unverified)
    "limits": "https://support.google.com/cloud/answer/7454865",  # (unverified)
}


class SetupBridge:
    def __init__(self, owner):
        self.owner = owner
        self.lock = threading.RLock()
        self.pending = None

    def request(self, action, data):
        try:
            with self.lock:
                if self.owner.session_state == "LOCKED":
                    raise setup.SetupError("Unlock your mailbox first.")
                return {"success": True, **self._perform(action, data)}
        except setup.SetupError as exc:
            return {"success": False, "message": str(exc)}
        except Exception:
            return {"success": False, "message": "Could not complete setup. Check your file and try again."}

    def _perform(self, action, data):
        if action == "open":
            url = GOOGLE_PAGES.get(data.get("page"))
            if not url or not webbrowser.open(url):
                raise setup.SetupError("We couldn’t open your browser. Check your default browser and try again.")
            return {}
        if action == "cancel":
            self.pending = None
            return {}
        if action == "status":
            try:
                fields = setup.current()
            except Exception:
                return {"configured": False, "notice": "Unlock Windows or replace your group setup."}
            result = {"configured": bool(fields)}
            if fields:
                result.update(clientId=fields[0], server=fields[2], name=fields[3])
            else:
                _, _, msg = config.load_google_client_config(allow_bundled=False)
                if msg and msg.startswith("This is a Web client."):
                    result["notice"] = msg
            return result
        if action == "enroll":
            if not config.get_directory_server_url() or not self.owner.account_email:
                return {"ready": False}
            return {"ready": bool(self.owner._ensure_directory_session())}
        if action == "invite":
            fields = setup.current()
            if not fields:
                raise setup.SetupError(setup.MISSING)
            code = setup.encode(*fields[:3], data.get("name") or None)
            return {"invitation": code, "checksum": setup.checksum(code)}
        if action in {"manual", "file", "paste", "address"}:
            self.pending = None
            if action == "manual":
                fields = setup.pair(data.get("clientId"), data.get("secret"))
            elif action == "paste":
                fields = setup.decode(data.get("code"))
            elif action == "address":
                fields = setup.current()
                if not fields:
                    raise setup.SetupError(setup.MISSING)
            else:
                win = webview.active_window() or (webview.windows[0] if webview.windows else None)
                if not win:
                    raise setup.SetupError("No active window available.")
                chosen = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                                file_types=("JSON Files (*.json)",))
                if not chosen:
                    raise setup.SetupError("No file selected. Nothing changed.")
                fields = setup.import_file(chosen[0])
            handle = secrets.token_hex(16)
            self.pending = (handle, fields, action, time.monotonic() + 600)
            return {"handle": handle, "clientId": fields[0], "server": fields[2], "name": fields[3],
                    "checksum": setup.checksum(data["code"]) if action == "paste" else None}
        if action == "leave":
            self.pending = None
            self._change(None, True)
            return {"signedOut": True}
        if action != "save" or not self.pending:
            raise setup.SetupError("Review setup again.")
        handle, fields, method, deadline = self.pending
        if data.get("handle") != handle or time.monotonic() > deadline:
            self.pending = None
            raise setup.SetupError("Review setup again.")
        if method == "paste" and fields[2] and data.get("confirmed") is not True:
            raise setup.SetupError("Check the confirmation code with your admin first.")
        server = None
        if data.get("skip") is not True:
            server = setup.server_origin(data.get("server"))
            if method == "paste" and fields[2] and server != fields[2]:
                raise setup.SetupError("Ask your admin for a new invitation.")
            setup.health(server)
        try:
            old = setup.current()
        except Exception:
            if data.get("replace") is not True:
                raise setup.SetupError("Confirm replacement before changing your group.") from None
            old = None
        new = [*fields[:2], server, fields[3]]
        if old and old[2] and server != old[2] and method == "address":
            raise setup.SetupError("Leave your current group before changing servers.")
        replace = bool((old and (old[:2] != new[:2] or (old[2] and old[2] != server)))
                       or (not old and self.owner.account_email))
        if replace and data.get("replace") is not True:
            raise setup.SetupError("Confirm replacement before changing your group.")
        self._change(new, replace)
        self.pending = None
        return {"signedOut": replace}

    def _change(self, fields, sign_out):
        if self.owner.session_state == "AUTHENTICATING":
            raise setup.SetupError("Cancel sign-in first.")
        setup.store(fields)
        if sign_out:
            self.owner.cancelGoogleAuth()
            # Local sign-out only. Do not revoke access on other devices.
            self.owner.logout(local_only=True)
            for path in config.get_user_config_dir().glob("gmail_token*.json"):
                if path.name == "gmail_token.json" or path.name.startswith("gmail_token_"):
                    path.unlink(missing_ok=True)
        self.owner.saveSettings({"directoryUrl": fields[2] if fields else ""})
