
"""Opt-in Google client; credentials never become model tools or task input."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from itertools import count
from time import monotonic
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .contracts import ContractError, slug

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
GMAIL = "https://gmailmcp.googleapis.com/mcp/v1"
CALENDAR = "https://calendarmcp.googleapis.com/mcp/v1"
ROOT_SCOPE = "https://www.googleapis.com/auth/"
PERMISSIONS = {
    "gmail": ROOT_SCOPE + "gmail.messages.readonly",
    "calendar": ROOT_SCOPE + "calendar.events.readonly",
}
SERVICE = "agentkit.google-workspace-mcp"
TOOLS = {"search_threads": ("gmail", GMAIL), "list_events": ("calendar", CALENDAR)}
MAX_RESPONSE = 2_000_000


def _vault():
    try:
        import keyring
    except ImportError as exc:
        raise ContractError("Install the Google extra: python -m pip install -e '.[google]'") from exc
    backend = keyring.get_keyring()
    if type(backend).__module__ not in {
        "keyring.backends.Windows", "keyring.backends.macOS",
        "keyring.backends.SecretService", "keyring.backends.kwallet",
    }:
        raise ContractError("No supported OS credential vault; no token file will be written.")
    return backend


def _credentials_imports():
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise ContractError("Install the Google extra: python -m pip install -e '.[google]'") from exc
    return AuthorizedSession, Credentials, InstalledAppFlow


def connect(profile: str, config: Path, permissions: list[str]) -> dict:
    key = slug(profile)
    if not permissions or set(permissions) - PERMISSIONS.keys():
        raise ContractError("Select known Google permissions.")
    if not permissions or any(permission not in PERMISSIONS for permission in permissions):
        raise ContractError("The Google MCP connector only grants Gmail or Calendar read access.")
    scopes = [PERMISSIONS[p] for p in dict.fromkeys(permissions)]
    _, _, flow_class = _credentials_imports()
    vault = _vault()
    try:
        if config.stat().st_size > 32_768:
            raise ValueError()
        installed = json.loads(config.read_text("utf-8-sig"))["installed"]
        cid, secret = installed["client_id"], installed["client_secret"]
        if not isinstance(cid, str) or not cid.endswith(".apps.googleusercontent.com"):
            raise ValueError()
        if not isinstance(secret, str) or not secret or len(secret) > 256:
            raise ValueError()
        if installed["token_uri"] != TOKEN or installed["auth_uri"] not in {
            AUTH, "https://accounts.google.com/o/oauth2/auth",
        }:
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ContractError("Use a Google OAuth client JSON for a Desktop app.") from exc
    try:
        flow = flow_class.from_client_config({"installed": {
            "client_id": cid, "client_secret": secret,
            "auth_uri": AUTH, "token_uri": TOKEN,
            "redirect_uris": ["http://localhost"],
        }}, scopes=scopes, autogenerate_code_verifier=True)
        credentials = flow.run_local_server(
            host="127.0.0.1", port=0, open_browser=True, timeout_seconds=180,
            access_type="offline", prompt="consent", authorization_prompt_message=None,
            success_message="Google authorization complete. You can close this tab.",
        )
        granted = credentials.granted_scopes
        if granted is not None and set(granted) != set(scopes):
            raise ContractError("Google granted different scopes than requested. Nothing saved.")
        if not credentials.refresh_token:
            raise ContractError("Google did not return an offline grant. Nothing saved.")
        vault.set_password(SERVICE, key, json.dumps({
            "client_id": cid, "client_secret": secret,
            "refresh_token": credentials.refresh_token, "scopes": scopes,
        }))
    except ContractError:
        raise
    except Exception:
        raise ContractError("Google consent or credential storage failed. Check the client setup and try again.") from None
    return {"profile": key, "connected": sorted(set(permissions))}


def disconnect(profile: str) -> dict:
    key = slug(profile)
    vault = _vault()
    try:
        if vault.get_password(SERVICE, key):
            vault.delete_password(SERVICE, key)
    except Exception:
        raise ContractError("Could not remove the local Google credential.") from None
    return {"profile": key, "local_credential_removed": True}


class Google:
    def __init__(self, session, scopes):
        self.session = session
        self.scopes = frozenset(scopes)
        self._ids = count(1)

    @classmethod
    def from_profile(cls, profile: str) -> Google:
        key = slug(profile)
        session_class, credentials_class, _ = _credentials_imports()
        vault = _vault()
        try:
            stored = vault.get_password(SERVICE, key)
            if not stored:
                raise ContractError("Google profile not connected. Run agentkit google connect first.")
            data = json.loads(stored)
            scopes = data["scopes"]
            if not scopes or set(scopes) - set(PERMISSIONS.values()):
                raise ValueError()
            credentials = credentials_class(
                token=None, refresh_token=data["refresh_token"], token_uri=TOKEN,
                client_id=data["client_id"], client_secret=data["client_secret"], scopes=scopes,
            )
            # Do not let the transport retry a POST on a returned 401.
            return cls(session_class(credentials, max_refresh_attempts=0), scopes)
        except ContractError:
            raise
        except Exception:
            raise ContractError("Google credentials could not be loaded. Reconnect this profile.") from None

    def close(self):
        self.session.close()

    def _call(self, tool: str, arguments: dict) -> dict:
        if tool not in TOOLS:
            raise ContractError("Only fixed Google MCP read tools are available.")
        permission, endpoint = TOOLS[tool]
        if PERMISSIONS[permission] not in self.scopes:
            raise ContractError(f"Google profile requires read permission: {permission}")
        request_id = next(self._ids)
        payload = {
            "jsonrpc": "2.0", "id": request_id, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        try:
            # Google documents direct tools/call for these remote endpoints.
            # Do not retry, follow redirects, or negotiate a fallback endpoint.
            with self.session.request(
                "POST", endpoint, json=payload, stream=True, timeout=(5, 15),
                allow_redirects=False, headers={
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                },
            ) as response:
                if response.status_code in {401, 403}:
                    raise ContractError(
                        "Google MCP access denied. Check the AI-agent OAuth client, enabled MCP service and account permission."
                    )
                if response.status_code != 200:
                    raise ContractError(f"Google MCP returned HTTP {response.status_code}.")
                kind = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                if kind not in {"application/json", "text/event-stream"}:
                    raise ContractError("Unsupported Google MCP response type.")
                return _result(response, kind, request_id)
        except ContractError:
            raise
        except Exception:
            raise ContractError("Google MCP request failed. Check the network and OAuth consent.") from None

    def inbox(self, limit: int, query: str = "") -> dict:
        _limit(limit, 1, 25, "Inbox limit")
        if len(query) > 500:
            raise ContractError("Gmail query may have at most 500 characters.")
        page = self._call("search_threads", {
            "pageSize": limit, "query": "in:inbox" + (" (" + query + ")" if query else ""),
            "includeTrash": False, "view": "THREAD_VIEW_SUMMARY",
        })
        result = []
        for thread in _array(page, "threads")[:limit]:
            selected = _array(thread, "messages")
            if not selected:
                continue
            latest = selected[-1]
            labels = _array(latest, "labelIds", objects=False)
            if "INBOX" not in labels:
                # The last message in a matching thread may itself be sent/archived.
                continue
            result.append({
                "thread_id": _text(thread.get("id"), 128),
                "message_id": _text(latest.get("id"), 128),
                "date": _text(latest.get("date"), 40),
                "from": _text(latest.get("sender"), 240),
                "subject": _text(latest.get("subject"), 240),
                "labels": [label[:128] for label in labels[:20]],
                "excerpt": _text(latest.get("snippet"), 420),
            })
        return {"messages": result, "more": bool(page.get("nextPageToken")),
                "restricted_content_omitted": bool(page.get("omittedContent"))}

    def calendar(self, days: int, limit: int, *, zone=None, now=None) -> dict:
        _limit(days, 1, 31, "Calendar days")
        _limit(limit, 1, 30, "Calendar limit")
        args = {"pageSize": limit, "orderBy": "startTime"}
        if zone:
            try:
                local = ZoneInfo(zone)
            except (ValueError, ZoneInfoNotFoundError):
                raise ContractError("Use an IANA time zone such as Europe/Vienna.") from None
            start = (now or datetime.now(local)).astimezone(local).replace(tzinfo=None, microsecond=0)
            args.update(timeZone=zone, startTime=start.isoformat(),
                        endTime=(start + timedelta(days=days)).isoformat())
        elif days != 7:
            raise ContractError("Specify --timezone for a window other than the default 7 days.")
        page = self._call("list_events", args)
        return {"calendar": "primary", "days": days, "calendar_timezone": _text(page.get("timeZone"), 80),
                "events": [_event(item) for item in _array(page, "events")[:limit]],
                "more": bool(page.get("nextPageToken"))}


def _envelope(message, expected_id):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise ContractError("Malformed Google MCP JSON-RPC response.")
    if "method" in message:
        # The connector advertises no elicitation. A server request is never
        # answered automatically; unknown notifications are not interpreted.
        raise ContractError("Google MCP sent an unsupported request or notification. Stopped.")
    if type(message.get("id")) is not int or message["id"] != expected_id:
        raise ContractError("Unexpected Google MCP response ID.")
    if "error" in message:
        raise ContractError("Google MCP declined the tool call. No alternate access path was used.")
    result = message.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        raise ContractError("Google MCP tool failed or required additional approval.")
    data = result.get("structuredContent")
    if data is None:
        content = result.get("content")
        if (not isinstance(content, list) or len(content) != 1
                or not isinstance(content[0], dict) or content[0].get("type") != "text"
                or not isinstance(content[0].get("text"), str)):
            raise ContractError("Google MCP did not provide a supported tools response.")
        data = _json(content[0]["text"])
    if not isinstance(data, dict):
        raise ContractError("Google MCP did not return an object.")
    return data


def _json(raw):
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        raise ContractError("Invalid JSON in Google MCP response.") from None


def _result(response, kind, request_id):
    deadline = monotonic() + 20
    # Limit decoded response size, including a streaming error payload.
    size = 0
    buffer = bytearray()
    for chunk in response.iter_content(chunk_size=4096):
        size += len(chunk)
        if size > MAX_RESPONSE or monotonic() > deadline:
            raise ContractError("Google MCP response exceeded the limit.")
        buffer.extend(chunk)
        if kind == "text/event-stream":
            buffer = bytearray(buffer.replace(b"\r\n", b"\n"))
            while (edge := buffer.find(b"\n\n")) != -1:
                event = bytes(buffer[:edge])
                del buffer[:edge + 2]
                lines = [line[5:].lstrip(b" ") for line in event.splitlines() if line.startswith(b"data:")]
                if lines:
                    return _envelope(_json(b"\n".join(lines)), request_id)
    if kind == "application/json":
        return _envelope(_json(buffer), request_id)
    raise ContractError("Google MCP stream ended before returning a result.")


def _array(item, name, *, objects=True):
    result = item.get(name, [])
    expected = dict if objects else str
    if not isinstance(result, list) or any(not isinstance(value, expected) for value in result):
        raise ContractError("Unexpected Google MCP data.")
    return result


def _limit(value, lower, upper, label):
    if not isinstance(value, int) or not lower <= value <= upper:
        raise ContractError(f"{label} must be {lower} to {upper}.")


def _text(value, size):
    return value[:size] if isinstance(value, str) else ""


def _event(item: dict) -> dict:
    fields = {"id": 128, "summary": 200, "status": 32, "location": 300, "htmlLink": 300}
    result = {key: _text(item.get(key), length) for key, length in fields.items()}
    for key in ("start", "end"):
        point = item.get(key, {})
        if not isinstance(point, dict):
            raise ContractError("Unexpected Google Calendar date.")
        result[key] = {field: _text(point.get(field), 80)
                       for field in ("dateTime", "date", "timeZone") if field in point}
    return result
