import json
from unittest.mock import Mock

import pytest

from core import key_discovery as discovery


@pytest.mark.parametrize("setting", [None, False, "true", 1, True])
def test_wkd_consent_is_explicit_and_revocable(tmp_path, monkeypatch, setting):
    monkeypatch.setattr(discovery, "get_vault_path", lambda: tmp_path / "vault.sqlite")
    path = tmp_path / "settings.json"
    service = discovery.CachedKeyDiscoveryService()
    email = "contact@example.org"
    lookup = Mock(return_value=discovery.DiscoveryResult(email=email, status=discovery.DiscoveryStatus.NOT_FOUND))
    monkeypatch.setattr(service.wkd, "lookup", lookup)
    if setting is not None:
        path.write_text(json.dumps({"enableWkd": setting}))
    service.discover(email)
    assert lookup.call_count == int(setting is True)
    path.write_text('{"enableWkd": false}')
    service.discover(email, force_refresh=True)
    assert lookup.call_count == int(setting is True)
    path.write_text("{")
    service.discover(email, force_refresh=True)
    assert lookup.call_count == int(setting is True)
