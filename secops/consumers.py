"""Authenticated WebSocket consumer pushing live snapshot notifications."""

from __future__ import annotations

import json
from typing import Any

from channels.generic.websocket import AsyncWebsocketConsumer

from .services import CHANNELS_GROUP
from .settings_helpers import secops_enabled


class SecOpsLiveConsumer(AsyncWebsocketConsumer):
    async def connect(self) -> None:
        user = self.scope.get("user")
        if not secops_enabled() or not (user and user.is_authenticated and user.is_active and user.is_superuser):
            await self.close(code=4404)
            return
        await self.channel_layer.group_add(CHANNELS_GROUP, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code: int) -> None:
        if getattr(self, "channel_layer", None):
            await self.channel_layer.group_discard(CHANNELS_GROUP, self.channel_name)

    async def secops_snapshot(self, event: dict[str, Any]) -> None:
        await self.send(text_data=json.dumps({"type": "snapshot", "data": event.get("payload", {})}))
