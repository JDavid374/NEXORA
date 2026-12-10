"""Pruebas unitarias del EventBus interno de dominio."""

from __future__ import annotations

from nexora.application.services.event_bus import DomainEvent, EventBus


def test_event_bus_publish_subscribe_and_isolation() -> None:
    bus = EventBus()
    received: list[str] = []

    def failing_handler(_evt: DomainEvent) -> None:
        raise RuntimeError("Fallo aislado")

    def healthy_handler(evt: DomainEvent) -> None:
        received.append(f"{evt.name}:{evt.payload['id']}")

    bus.subscribe("schedule.updated", failing_handler)
    bus.subscribe("schedule.updated", healthy_handler)
    bus.publish(DomainEvent(name="schedule.updated", payload={"id": 42}))

    assert received == ["schedule.updated:42"]

    bus.unsubscribe("schedule.updated", healthy_handler)
    bus.publish(DomainEvent(name="schedule.updated", payload={"id": 99}))
    assert received == ["schedule.updated:42"]
