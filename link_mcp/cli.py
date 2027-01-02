"""Run the registered MCP tools once, without an IDE or an extra server."""

import json
import sys

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

HELP = """With PROFILE alone, serve MCP over stdio. Add a tool to run it once.
  link_mcp PROFILE tools
  link_mcp PROFILE list_peers
  link_mcp PROFILE send '{"to":"lab/b","text":"Inspect the build","work":{}}'
  link_mcp PROFILE wait_reply '{"eventId":"...","timeout":30}'
  link_mcp PROFILE send -    (read one JSON object from stdin)

For a local user's scheduled work use --owner HOME, where HOME is the
private Node data directory. Run as the Node owner. Results go to the
personal inbox automatically. Only local native Agents are eligible.
  link_mcp --owner HOME list_peers
  link_mcp --owner HOME send '{"to":"codex","work":{},"text":"Summarize today"}'
  link_mcp --owner HOME list_threads '{"peer":"codex","native":true}'
  link_mcp --owner HOME send '{"to":"codex","work":{},"threadId":"...","text":"Continue"}'

Use threadId from a receipt or list_threads. Owner jobs start fresh by
default. Reuse clientRequestId only for retries of the same occurrence.
A receipt confirms submission. Check wait_reply for the result, using
timeout 0 for a snapshot. A wait timeout leaves work running.

Only schedule at the user's request. Use absolute paths and local time.
Name the job link-<agent>-<job>, for example link-codex-morning-news.
  Linux    systemd --user timer and oneshot service, or cron 0 9 * * *
  Windows  Task Scheduler daily trigger with link_mcp.exe
  macOS    launchd LaunchAgent with StartCalendarInterval
Check the command, HOME and Agent before changing an existing job.
Verify the next run. Keep credentials out of arguments and logs."""


class LinkError(ToolError):
    """Keep the Node's failure category across MCP's tool exception wrapper."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(f"[{code}] {message}")


def fail(code, message):
    print(json.dumps({"error": {"code": code, "message": message}}), file=sys.stderr)
    raise SystemExit({"invalid": 2, "rejected": 3, "conflict": 4}.get(code, 1))


async def invoke(server, tool, raw):
    if tool == "tools":
        return [t.model_dump(by_alias=True, exclude_none=True) for t in await server.list_tools()]
    try:
        params = json.loads(sys.stdin.buffer.read() if raw == "-" else raw)
    except ValueError:
        fail("invalid", "expected a JSON object")
    if not isinstance(params, dict):
        fail("invalid", "expected a JSON object")
    try:
        result = await server.call_tool(tool, params)
    except UnexpectedToolError:
        fail("unknown", "tool failed, check delivery before retrying")
    except ToolError as exc:
        cause = exc.__cause__ or exc
        if isinstance(cause, LinkError):
            fail(cause.code, str(cause))
        fail("invalid", "check the tool name and parameters with tools")
    return result.structured_content
