from pathlib import Path


def test_kirugram_imports():
    from importlib.metadata import version

    import kirugram
    from kirugram import Client, filters
    from kirugram.raw.types import InputGroupCallSlug

    assert kirugram.__version__ == "2.2.28"
    assert version("Kirugram") == "2.2.28"
    assert Client is kirugram.Client
    assert filters is kirugram.filters
    assert InputGroupCallSlug is not None


def test_start_script_installs_pinned_kirugram_source():
    start_script = (Path(__file__).resolve().parents[1] / "start").read_text()
    assert "Kirugram @ git+https://github.com/KIRU-OP/Kirugram.git@ccc63e06ea5221b954740e5bac85015f84cef3f7" in start_script
    assert 'KIRUGRAM_VERSION="2.2.28"' in start_script
    assert "Kirugram 2.2.28 and PyTgCalls compatibility OK" in start_script
    assert "from kirugram.compat.pytgcalls import install" in start_script


def test_voice_stack_versions():
    from importlib.metadata import version

    assert version("py-tgcalls") == "3.0.1"
    assert version("ntgcalls") == "3.0.7"


def test_pytgcalls_accepts_kirugram_client():
    import kirugram
    from kirugram.compat.pytgcalls import install

    assert install()

    from pytgcalls import PyTgCalls
    from pytgcalls.mtproto.bridged_client import BridgedClient

    client = kirugram.Client("kirugram-pytgcalls-test", 12345, "0" * 32)
    calls = PyTgCalls(client)

    assert calls is not None
    assert BridgedClient.package_name(client) == "pyrogram"
