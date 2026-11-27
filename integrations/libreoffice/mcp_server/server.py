#!/usr/bin/env python3
import json
import sys
import urllib.request


SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = 1
BRIDGE_URL = "http://127.0.0.1:8766/"
ACTIONS = [
    "status",
    "list_documents",
    "attach_document",
    "list_sheets",
    "read_range",
    "write_range",
    "undo",
    "select_range",
    "calculate_all",
    "save",
]

TOOL = {
    "name": "libreoffice_calc",
    "description": "Управляет явно выбранной открытой книгой LibreOffice Calc. Не создаёт копии, не закрывает документ и не сохраняет без approved=true. Для write_range нужны request_id, expected и approved=true.",
    "inputSchema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "payload"],
        "properties": {
            "action": {"enum": ACTIONS},
            "payload": {"type": "object", "additionalProperties": True},
        },
    },
}


def call_bridge(action, payload):
    body = json.dumps({"action": action, "payload": payload}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(BRIDGE_URL, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("success"):
        raise RuntimeError(result.get("error") or "LibreOffice bridge rejected the request")
    return result["result"]


def response(message_id, result=None, error=None):
    message = {"jsonrpc": "2.0", "id": message_id}
    if error is not None:
        message["error"] = error
    else:
        message["result"] = result
    return message


def handle(message):
    method = message.get("method")
    message_id = message.get("id")
    if method == "initialize":
        requested = (message.get("params") or {}).get("protocolVersion")
        return response(message_id, {
            "protocolVersion": requested or "2025-06-18",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "teplopoteri-libreoffice-calc", "version": SERVER_VERSION},
        })
    if method == "ping":
        return response(message_id, {})
    if method == "tools/list":
        return response(message_id, {"tools": [TOOL]})
    if method == "tools/call":
        params = message.get("params") or {}
        if params.get("name") != TOOL["name"]:
            return response(message_id, error={"code": -32602, "message": "Unknown tool"})
        arguments = params.get("arguments") or {}
        action = arguments.get("action")
        payload = arguments.get("payload")
        if action not in ACTIONS or not isinstance(payload, dict):
            return response(message_id, error={"code": -32602, "message": "Invalid action or payload"})
        try:
            result = call_bridge(action, payload)
            text = json.dumps(result, ensure_ascii=False)
            return response(message_id, {"content": [{"type": "text", "text": text}], "isError": False})
        except Exception as error:
            return response(message_id, {"content": [{"type": "text", "text": str(error)}], "isError": True})
    if message_id is None:
        return None
    return response(message_id, error={"code": -32601, "message": "Method not found"})


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            reply = handle(message)
        except Exception as error:
            reply = response(None, error={"code": -32700, "message": str(error)})
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
