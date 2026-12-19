from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("root,guard", [("QuMail/frontend", "import.meta.env.DEV"),
                                       ("QuMail_App", "__DEV__")])
def test_release_offers_google_only(root, guard):
    for name, label in [("SignInModal", "Option 2" if root == "QuMail_App" else "AUTHENTICATED EMAIL FORM"),
                        ("SettingsModal", "Microsoft 365 & Outlook")]:
        source = (ROOT / root / "src/components" / (name + ".tsx")).read_text(encoding="utf8")
        assert f"const experimentalAccounts = {guard} && " in source
        public, gated = source.split("{experimentalAccounts && <>")
        assert "Google" in public
        assert label in gated.split("</>}")[0]
        if root == "QuMail_App" and name == "SignInModal":
            assert "{experimentalAccounts && showAppPasswordMode && (" in source


def test_directory_requires_explicit_local_address(tmp_path, monkeypatch):
    from core import config
    from core.cloud_directory import CloudDirectoryClient
    monkeypatch.setattr(config, "get_vault_path", lambda: tmp_path / "vault")
    assert config.get_directory_server_url() == ""
    with pytest.raises(ValueError, match="directory address"):
        CloudDirectoryClient().get_challenge()
    settings = tmp_path / "settings.json"
    settings.write_text('{"directoryUrl":"http://invalid.test"}')
    assert not config.get_directory_server_url()
    settings.write_text('{"directoryUrl":"https://group.example.org/"}')
    assert CloudDirectoryClient().base_url == "https://group.example.org"
