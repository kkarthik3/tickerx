"""WebSocket endpoint ``/ws``.

Auth: access token in the ``Sec-WebSocket-Protocol`` header as ``utp.v1, token.<jwt>`` (browser
friendly, keeps the token out of URLs and logs), or ``?token=`` for non-browser clients.
Client messages: ``{"op":"subscribe","topics":[...]}``, ``{"op":"unsubscribe","topics":[...]}``,
``{"op":"ping"}``. Server messages: ``{"topic": ..., "data": ...}``.
"""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.errors import AppError
from app.core.security import decode_access_token
from app.realtime.hub import HUB, Client

router = APIRouter()
MAX_TOPICS = 300


def _token(ws: WebSocket) -> tuple[str | None, str | None]:
    proto = ws.headers.get("sec-websocket-protocol", "")
    parts = [p.strip() for p in proto.split(",") if p.strip()]
    for p in parts:
        if p.startswith("token."):
            return p[6:], "utp.v1" if "utp.v1" in parts else None
    return ws.query_params.get("token"), None


@router.websocket("/ws")
async def websocket(ws: WebSocket) -> None:
    token, subprotocol = _token(ws)
    try:
        data = decode_access_token(token or "")
    except AppError:
        await ws.close(code=4401)
        return
    await ws.accept(subprotocol=subprotocol)
    client = Client(user_id=int(data["sub"]), role=data.get("role", "viewer"))
    client.topics.update({"jobs", "alerts", "scheduler"})
    HUB.add(client)

    async def sender() -> None:
        while True:
            msg = await client.queue.get()
            await ws.send_text(msg)

    send_task = asyncio.create_task(sender())
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            op = msg.get("op")
            topics = [str(t) for t in msg.get("topics", [])][:MAX_TOPICS]
            if op == "subscribe":
                client.topics.update(topics)
                client.topics = set(list(client.topics)[:MAX_TOPICS])
                await ws.send_text(json.dumps({"topic": "_ack", "data": sorted(client.topics)}))
                HUB.notify_subscribed(client, [t for t in topics if t in client.topics])
            elif op == "unsubscribe":
                client.topics.difference_update(topics)
            elif op == "ping":
                await ws.send_text(json.dumps({"topic": "_pong", "data": None}))
    except WebSocketDisconnect:
        pass
    finally:
        send_task.cancel()
        HUB.remove(client)
