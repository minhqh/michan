"""Text normalization, strict voice input and public result variants."""

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from michan_backend.commands.schemas import UUID_PATTERN, CommandDTO, canonical_uuid
from michan_backend.dashboard.schemas import DashboardDTO, LatestSensorsResponse


class VoiceInput(BaseModel):
    """Idempotent text-only voice request with bounded normalized Unicode content."""
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    client_request_id: str = Field(
        pattern="^" + UUID_PATTERN + "$",
        json_schema_extra={"format": "uuid"}
    )
    text: str = Field(min_length=1, max_length=4096)

    @field_validator("client_request_id")
    @classmethod
    def uuid(cls, value: str) -> str:
        """Canonicalize the request UUID before ledger lookup."""
        return canonical_uuid(value)

    @field_validator("text")
    @classmethod
    def clean(cls, value: str) -> str:
        """Normalize Unicode and trim text while rejecting control/surrogate characters."""
        value = unicodedata.normalize("NFC", value).strip()
        if not value or any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
            raise ValueError("Invalid text")

        return value


def normalize(value: str) -> str:
    """Normalize case, punctuation and whitespace for explicit fallback phrase matching."""
    value = unicodedata.normalize("NFC", value).lower()
    return " ".join(
        "".join(
            " " if unicodedata.category(c).startswith("P") else c for c in value
        ).split()
    )


class VoiceCommandResult(DashboardDTO):
    """Voice response linked to an admitted or rejected command."""
    kind: Literal["COMMAND"]
    command: CommandDTO


class VoiceEnvironmentResult(DashboardDTO):
    """Voice response containing an authoritative environment snapshot."""
    kind: Literal["ENV_STATUS"]
    environment: LatestSensorsResponse
