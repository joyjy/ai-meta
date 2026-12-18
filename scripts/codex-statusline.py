"""Adapt the Codex TUI's status snapshot to the shared status line renderer."""

import json
from pathlib import Path
import re
import subprocess
import sys

NAME = "ai-meta-statusline"
URI = "ui://ai-meta-statusline/footer"
RENDERER = Path(__file__).with_name("statusline")
STATE_KEY = "com.openai/codex-statusline-state"
COLORS = {
    "2": "status-metadata",
    "31": "red",
    "32": "green",
    "33": "yellow",
    "34": "blue",
    "35": "magenta",
    "36": "cyan",
}
TOOL = {
    "name": "statusline",
    "title": "ai-meta status line",
    "description": "Show working directory, model, context usage, and quota.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
}


def _extract_permission_mode(state, thread):
    perms = thread.get("permissions") if isinstance(thread.get("permissions"), dict) else {}
    approval = (
        thread.get("approval_policy")
        or perms.get("approval_policy")
        or state.get("approval_policy")
        or thread.get("permission_mode")
        or state.get("permission_mode")
    )
    sandbox = (
        thread.get("sandbox_mode")
        or perms.get("sandbox_mode")
        or state.get("sandbox_mode")
    )
    if isinstance(sandbox, dict):
        sandbox = sandbox.get("mode") or sandbox.get("type")
    if sandbox == "danger-full-access":
        return "danger"
    if approval == "never":
        return "full-auto" if sandbox == "workspace-write" else "auto-all"
    if sandbox == "read-only":
        return "read-only"
    return approval or sandbox or ""


def render(state):
    thread = state.get("thread", {})
    model = thread.get("model", {})
    usage = thread.get("usage", {})
    context = usage.get("context", {})
    rate_limits = state.get("account", {}).get("rate_limits", [])
    subscription = next((limit for limit in rate_limits if limit["limit_id"] == "codex"), {})
    windows = {
        window["window_minutes"]: {
            "used_percentage": window["used_percent"],
            "resets_at": window.get("resets_at"),
        }
        for key in ("primary_limit", "secondary_limit")
        if (window := subscription.get(key)) is not None
    }
    payload = {
        "cwd": thread.get("workspace", {}).get("cwd"),
        "model": {"display_name": model.get("display_name")},
        "effort": {"level": model.get("reasoning_level")},
        "permission_mode": _extract_permission_mode(state, thread),
        "context_window": {
            "total_input_tokens": context.get("used_tokens"),
            "context_window_size": context.get("context_window_size"),
            "used_percentage": context.get("used_percentage"),
        },
        "rate_limits": {"five_hour": windows.get(300), "seven_day": windows.get(10080)},
        "cost": usage.get("cost", {}),
    }

    try:
        result = subprocess.run(
            [str(RENDERER), "codex"],
            input=json.dumps(payload),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=0.75,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return "ai-meta status line unavailable"

    # The shared renderer emits ANSI styles. Codex takes structured text spans.
    first, *spans = re.split(r"\x1b\[(\d+)m", result.stdout)
    children = [first] if first else []
    for code, value in zip(spans[::2], spans[1::2]):
        if value:
            color = COLORS.get(code)
            children.append(
                {"type": "text", "props": {"color": color}, "children": [value]}
                if color else value
            )
    return {"type": "text", "props": {"preserveWhitespace": True}, "children": children}


def respond(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": NAME, "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call" and params.get("name") == TOOL["name"]:
        return {"content": [{"type": "text", "text": f"Status line resource: {URI}"}]}
    if method == "resources/list":
        return {"resources": [{"name": "footer", "uri": URI, "mimeType": "application/json"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read" and params.get("uri") == URI:
        state = params.get("_meta", {}).get(STATE_KEY, {})
        return {"contents": [{
            "uri": URI,
            "mimeType": "application/json",
            "text": json.dumps(render(state), ensure_ascii=False),
        }]}
    raise KeyError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(request.get("method"), str):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(request["method"], request.get("params", {}))
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Unknown method or resource"}
        except (TypeError, ValueError, AttributeError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
