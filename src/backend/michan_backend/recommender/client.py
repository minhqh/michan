"""Bounded authenticated HTTP client; failures contain no request or response data."""

import asyncio
import json
from typing import Any

import httpx

from michan_backend.common.config import Settings

from .contract import RecommendResponse

MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_RESPONSE_BYTES = 128 * 1024


class RecommendUnavailable(Exception):
    """Safe failure code for a skipped analysis cycle."""


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys rather than accepting ambiguous policy fields."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def invalid_constant(value: str) -> None:
    """Reject NaN and Infinity anywhere, including metadata."""
    raise ValueError("Non-finite JSON")


class RecommendClient:
    """Perform a single request under a total deadline without redirects or proxies."""

    def __init__(self, settings: Settings) -> None:
        """Retain endpoint settings; no network or event-loop work during construction."""
        self.settings = settings

    async def recommend(self, history: list[dict[str, Any]]) -> RecommendResponse:
        """Send the complete bounded observation window or fail before sending."""
        if not self.settings.recommend_url:
            raise RecommendUnavailable("RECOMMENDER_DISABLED")
        body = json.dumps({"command_history": history, "observation_days": 14,
                           "max_recommendations": 10}, allow_nan=False).encode()
        if len(body) > MAX_REQUEST_BYTES:
            raise RecommendUnavailable("RECOMMENDER_HISTORY_TOO_LARGE")
        headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
        if self.settings.ai_credential:
            headers["Authorization"] = "Bearer " + self.settings.ai_credential.get_secret_value()
        try:
            async with asyncio.timeout(self.settings.recommend_timeout_seconds):
                async with httpx.AsyncClient(timeout=self.settings.recommend_timeout_seconds,
                                             trust_env=False, follow_redirects=False) as client:
                    async with client.stream("POST", self.settings.recommend_url,
                                             content=body, headers=headers) as response:
                        response.raise_for_status()
                        if response.headers.get("content-encoding", "identity") != "identity":
                            raise ValueError("Unexpected compression")
                        payload = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(payload) + len(chunk) > MAX_RESPONSE_BYTES:
                                raise ValueError("Response too large")
                            payload.extend(chunk)
                        value = json.loads(payload, object_pairs_hook=unique_object,
                                           parse_constant=invalid_constant)
                        return RecommendResponse.model_validate(value)
        except (httpx.HTTPError, ValueError, TypeError, TimeoutError,
                RecursionError, OverflowError):
            raise RecommendUnavailable("RECOMMENDER_UNAVAILABLE") from None
