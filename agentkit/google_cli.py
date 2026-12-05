
"""Local, read-only operator commands. No Google data flows into AgentKit runs."""

from pathlib import Path

from . import google_workspace as workspace


def register(commands):
    root = commands.add_parser("google", help="Read Gmail and Google Calendar through Google MCP")
    ops = root.add_subparsers(dest="google_command", required=True)
    for name in ("connect", "disconnect", "inbox", "calendar"):
        cmd = ops.add_parser(name)
        cmd.add_argument("--profile", default="personal")
        if name == "connect":
            cmd.add_argument("--client", type=Path, required=True, help="Local AI-agent Desktop OAuth client JSON")
            cmd.add_argument("--permission", choices=tuple(workspace.PERMISSIONS),
                             action="append", required=True)
        if name == "inbox":
            cmd.add_argument("--limit", type=int, default=10)
            cmd.add_argument("--query", default="", help="Optional Gmail query within the inbox")
        if name == "calendar":
            cmd.add_argument("--days", type=int, default=7)
            cmd.add_argument("--timezone", help="IANA time zone, required for nondefault windows")
            cmd.add_argument("--limit", type=int, default=15)


def command(args):
    action = args.google_command
    if action == "connect":
        return workspace.connect(args.profile, args.client, args.permission)
    if action == "disconnect":
        return workspace.disconnect(args.profile)
    google = workspace.Google.from_profile(args.profile)
    try:
        if action == "inbox":
            return google.inbox(args.limit, args.query)
        return google.calendar(args.days, args.limit, zone=args.timezone)
    finally:
        google.close()

