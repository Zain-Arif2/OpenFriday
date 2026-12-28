"""Inference-engine adapter for the server's direct cloud router."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

from openjarvis.core.types import Message
from openjarvis.engine._base import InferenceEngine


class CloudRouterEngine(InferenceEngine):
    """Use the server cloud router so saved provider keys work in the SDK."""

    engine_id = "cloud_router"
    is_cloud = True

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if kwargs.get("tools"):
            raise NotImplementedError(
                "The direct cloud router does not support tool calling."
            )

        async def collect() -> str:
            parts = []
            async for token in self.stream(
                messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
            ):
                parts.append(token)
            return "".join(parts)

        return {
            "content": asyncio.run(collect()),
            "usage": {},
            "model": model,
            "finish_reason": "stop",
        }

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        from openjarvis.server.cloud_router import stream_cloud

        async for token in stream_cloud(
            model,
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            yield token

    def list_models(self) -> list[str]:
        return []

    def health(self) -> bool:
        return True

    def can_serve(self, model: str) -> bool:
        from openjarvis.server.cloud_router import is_cloud_model

        return is_cloud_model(model)


__all__ = ["CloudRouterEngine"]
