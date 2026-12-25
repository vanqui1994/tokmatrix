#!/usr/bin/env python3
"""MCP (Model Context Protocol) STDIO Server for SSMATool (Ninesnier mcp_setup.rs parity).

Exposes SSMATool capabilities over JSON-RPC 2.0 STDIO so AI assistants can:
- search_youtube_niche_channels
- gv_add_and_backfill_channel
- check_proxy_deep_health
- submit_tiktok_video_appeal
- mint_channel_mobile_device
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bkt_web import ninesnier_parity

MCP_TOOLS = [
    {
        "name": "search_youtube_niche_channels",
        "description": "Tìm kênh ngách YouTube Shorts theo từ khóa và tự động đối chiếu kênh TikTok trùng khớp.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string"},
                "max_results": {"type": "integer", "default": 10},
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "gv_add_and_backfill_channel",
        "description": "Thêm kênh nguồn (TikTok/Douyin/YouTube/FB/IG/Threads/X/Bilibili/Weibo) và quét tải bài mới chống trùng.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "backfill_count": {"type": "integer", "default": 5},
            },
            "required": ["url"],
        },
    },
    {
        "name": "check_proxy_deep_health",
        "description": "Kiểm tra sâu Proxy/VPN: Exit IP, DNSBL (Spamhaus/DroneBL) và STUN UDP (stun.l.google.com:19302).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "proxy_url": {"type": "string"},
            },
            "required": ["proxy_url"],
        },
    },
    {
        "name": "submit_tiktok_video_appeal",
        "description": "Gửi đơn kháng nghị vi phạm video (/tiktok/v1/mod/v1/submitAppeals) qua VPN cố định của kênh.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel_id": {"type": "integer"},
                "video_id": {"type": "string"},
                "appeal_reason": {"type": "string"},
            },
            "required": ["channel_id", "video_id"],
        },
    },
    {
        "name": "mint_channel_mobile_device",
        "description": "Sinh cố định hoặc đọc hồ sơ phần cứng Android (device_id, install_id, openudid, cdid) cho kênh.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel_id": {"type": "integer"},
                "force_new": {"type": "boolean", "default": False},
            },
            "required": ["channel_id"],
        },
    },
]


def get_mcp_config_snippet() -> Dict[str, Any]:
    return {
        "mcpServers": {
            "ssmatool": {
                "command": sys.executable,
                "args": [str(Path(__file__).resolve())],
            }
        }
    }


def _handle_rpc(req: Dict[str, Any]) -> Dict[str, Any]:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        res = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ssmatool-mcp", "version": "1.0.13"},
        }
    elif method == "tools/list":
        res = {"tools": MCP_TOOLS}
    elif method == "tools/call":
        tname = params.get("name")
        args = params.get("arguments") or {}
        if tname == "search_youtube_niche_channels":
            out = ninesnier_parity.search_youtube_niche_channels(
                args.get("keyword", ""), int(args.get("max_results", 10))
            )
        elif tname == "gv_add_and_backfill_channel":
            added = ninesnier_parity.gv_add_channel(
                args.get("url", ""), backfill_count=int(args.get("backfill_count", 5))
            )
            out = ninesnier_parity.gv_refresh_channel_backfill(added["id"]) if added.get("ok") else added
        elif tname == "check_proxy_deep_health":
            out = ninesnier_parity.check_proxy_deep_health(args.get("proxy_url", ""))
        elif tname == "submit_tiktok_video_appeal":
            out = ninesnier_parity.submit_tiktok_video_appeal(
                int(args["channel_id"]), str(args["video_id"]), str(args.get("appeal_reason") or "")
            )
        elif tname == "mint_channel_mobile_device":
            out = ninesnier_parity.mint_or_get_channel_mobile_device(
                int(args["channel_id"]), bool(args.get("force_new", False))
            )
        else:
            out = {"ok": False, "error": f"Unknown tool: {tname}"}
        res = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}
    else:
        res = {}
    return {"jsonrpc": "2.0", "id": req_id, "result": res}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if "id" in req:
                sys.stdout.write(json.dumps(_handle_rpc(req), ensure_ascii=False) + "\n")
                sys.stdout.flush()
        except Exception as e:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": str(e)}}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
