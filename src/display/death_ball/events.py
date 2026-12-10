"""Things worth a sound, particles or rumble, in the order they happened."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    kind: str
    side: object = None
    x: float = 0.0
    y: float = 0.0
    value: float = 0.0
    down: bool = False
    hard: bool = False
    own_goal: bool = False
