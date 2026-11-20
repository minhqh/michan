"""Draft NLP HTTP boundary. Fake servers are test tools, not a trained model."""

import asyncio
import json
import math

import httpx

from michan_backend.common.config import Settings

INTENTS = {
    "TURN_ON_FAN",
    "TURN_OFF_FAN",
    "TURN_ON_LIGHT",
    "TURN_OFF_LIGHT",
    "OPEN_DOOR",
    "CLOSE_DOOR",
    "GET_ENV_STATUS",
    "UNKNOWN",
}


class NLPUnavailable(Exception):
    """Recognition failed, timed out or returned an invalid closed response."""


class NLPAdapter:
    """Bounded external NLP client used outside database transactions."""
    def __init__(self, config: Settings) -> None:
        """Retain validated endpoint, timeout and optional AI credential configuration."""
        self.config = config

    def recognize(self, text: str) -> tuple[str, float]:
        """Run recognition from a synchronous worker and return intent/confidence."""
        if not self.config.nlp_url:
            raise NLPUnavailable()

        return asyncio.run(self._recognize(text))

    async def _recognize(self, text: str) -> tuple[str, float]:
        """Enforce timeout, response size and closed NLP output semantics."""
        headers = {}
        if self.config.ai_credential:
            headers["Authorization"] = (
                "Bearer " + self.config.ai_credential.get_secret_value()
            )

        try:
            async with asyncio.timeout(self.config.nlp_timeout_seconds):
                async with httpx.AsyncClient(
                    timeout=self.config.nlp_timeout_seconds,
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    async with client.stream(
                        "POST",
                        self.config.nlp_url,
                        json={"text": text},
                        headers=headers,
                    ) as response:
                        response.raise_for_status()
                        payload = bytearray()
                        async for chunk in response.aiter_bytes():
                            payload.extend(chunk)
                            if len(payload) > 16384:
                                raise ValueError("Response too large")

                        value = json.loads(payload)

            if (
                type(value) is not dict
                or set(value) != {"intent", "confidence"}
                or value["intent"] not in INTENTS
                or type(value["confidence"]) not in {int, float}
                or not math.isfinite(value["confidence"])
                or not 0 <= value["confidence"] <= 1
            ):
                raise ValueError("Invalid NLP response")

            return value["intent"], float(value["confidence"])
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            TimeoutError,
            OverflowError,
            RecursionError,
        ):
            raise NLPUnavailable() from None
