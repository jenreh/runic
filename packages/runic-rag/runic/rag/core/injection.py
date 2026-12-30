"""Take an object from the service registry of appkit-commons."""

from __future__ import annotations

from appkit_commons.registry import service_registry

__all__ = ["injected"]


def injected[T](kind: type[T]) -> T | None:
    """Return what the application has registered as *kind*, or None.

    ``service_registry().configure()`` registers each section of a configuration, and
    ``service_registry().register_as(Embedder, mine)`` an adapter for a port.
    """
    registry = service_registry()
    return registry.get(kind) if registry.has(kind) else None
