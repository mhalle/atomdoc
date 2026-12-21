"""``websockets`` is the ``server`` extra: the package works without it."""

import subprocess
import sys


def _run_without_websockets(code: str) -> subprocess.CompletedProcess[str]:
    # A fresh interpreter, because this one has already imported atomdoc.
    # None in sys.modules makes an import of that name raise ImportError.
    blocked = "import sys; sys.modules['websockets'] = None\n"
    return subprocess.run([sys.executable, "-c", blocked + code], capture_output=True, text=True)


def test_the_package_imports_and_runs():
    result = _run_without_websockets(
        "from atomdoc import Doc, Session, WebSocketTransport, node\n"
        "Item = node(type('Item', (), {'__annotations__': {'name': str}, 'name': ''}))\n"
        "doc = Doc(Item(name='a'))\n"
        "Session(doc)\n"
        "assert doc.root.name == 'a'\n"
    )
    assert result.returncode == 0, result.stderr


def test_the_transport_says_what_to_install():
    result = _run_without_websockets("from atomdoc import WebSocketTransport; WebSocketTransport()")
    assert result.returncode != 0
    assert "pip install 'websockets>=13.0'" in result.stderr
