"""Finite admission ownership; no network or database operations."""

from collections.abc import Callable
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from .models import Command


type AdmissionResources = list[tuple[Reservation[str], Command, int]]


class Reservation[T]:
    """Loop-owned credit, transferred once or released on rollback/cancellation."""

    def __init__(self, commit: Callable[[T], None], release: Callable[[], None]) -> None:
        """Own one credit with separate transfer and rollback-release callbacks."""
        self._commit = commit
        self._release = release
        self._owned = True

    def enqueue(self, value: T) -> None:
        """Transfer the reserved credit exactly once to its committed work owner."""
        if not self._owned:
            raise RuntimeError("Reservation is no longer caller-owned")

        self._commit(value)
        self._owned = False

    def release(self) -> None:
        """Return credit only while this reservation still owns it; repeated release is safe."""
        if self._owned:
            self._owned = False
            self._release()

    def __enter__(self) -> Self:
        """Return the reservation for scoped cleanup of untransferred credit."""
        return self

    def __exit__(self, *args: object) -> None:
        """Release caller-owned credit when leaving the scope, including on exceptions."""
        self.release()
