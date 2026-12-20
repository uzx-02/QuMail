from unittest.mock import Mock

from core.hsm.manager import HSMManager


def test_open_port_requires_healthy_data_from_current_reader(monkeypatch):
    monkeypatch.setattr(HSMManager, "start", lambda self: None)
    manager = HSMManager()
    reader = Mock(is_connected=True)
    reader.read_entropy.side_effect = [b"", bytes(range(256)), b"x" * 256]
    manager._reader = reader
    manager._poll_reader(reader)
    assert not manager.get_snapshot().is_hardware_active
    manager._poll_reader(reader)
    assert manager.get_snapshot().is_hardware_active
    manager._reader = Mock(is_connected=True)
    assert not manager.get_snapshot().is_hardware_active
    manager._reader = reader
    manager._poll_reader(reader)
    assert not manager.get_snapshot().is_hardware_active
