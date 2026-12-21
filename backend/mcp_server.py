#!/usr/bin/env python3
"""
OpenCinema v0.1 — Real stdio JSON-RPC 2.0 MCP Server.
Exposes 11 filmmaking tools wired directly to SQLite, the 6-agent AI Production Crew,
46-move camera vault, deterministic physics, Critic visual inspection, Blender 8K
adapter, ComfyUI adapter, OTIO exporter, FFmpeg MP4 renderer, and AST CodeSandbox.

Connect from OpenCode, Claude Code, or Claude Desktop via stdio transport.
NOTE: stdout is strictly reserved for JSON-RPC messages; all logs go to stderr.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from opencinema.config import DB_PATH, EXPORTS_DIR, RENDERS_DIR, ensure_dirs  # noqa: E402
from opencinema.crew import ProductionCrew  # noqa: E402
from opencinema.db import Database  # noqa: E402
from opencinema.mcp_tools import TOOLS, McpContext, handle_rpc  # noqa: E402,F401
from opencinema.ollama_client import OllamaClient  # noqa: E402

ensure_dirs()
db = Database(DB_PATH)
ctx = McpContext(db=db, crew=ProductionCrew(db=db, ollama=OllamaClient()), exports_dir=EXPORTS_DIR, renders_dir=RENDERS_DIR)


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        reply = handle_rpc(ctx, req)
        if reply is not None:
            _send(reply)


if __name__ == "__main__":
    main()
