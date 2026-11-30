"""A clean example module that should produce few or no findings."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Inventory:
    """A simple in-memory inventory."""

    items: dict[str, int] = field(default_factory=dict)

    def add(self, name: str, quantity: int = 1) -> int:
        """Add ``quantity`` units of ``name`` and return the new total."""
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        self.items[name] = self.items.get(name, 0) + quantity
        return self.items[name]

    def remove(self, name: str, quantity: int = 1) -> int:
        """Remove units, raising ``KeyError`` for unknown items."""
        current = self.items[name]
        if quantity > current:
            raise ValueError(f"cannot remove {quantity}; only {current} in stock")
        self.items[name] = current - quantity
        return self.items[name]
