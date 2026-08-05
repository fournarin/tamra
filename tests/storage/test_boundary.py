"""The concrete backend stays behind the protocol.

Record 001 defers a second storage backend rather than ruling it out, and that
deferral is only worth anything while the choice is still reachable. One
`from tamra.storage.local import LocalDiskStorage` in an ingestion module is
enough to make swapping backends a refactor instead of a configuration change —
and it is the kind of import that gets added for one quick fix and never
noticed again.

A structural test rather than a review habit, for the same reason
`test_packaging.py` exists.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "tamra"
STORAGE = SRC / "storage"


def _imports(module: Path) -> set[str]:
    tree = ast.parse(module.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


def test_no_module_outside_the_storage_package_names_the_concrete_backend() -> None:
    offenders = {
        module.relative_to(SRC).as_posix()
        for module in SRC.rglob("*.py")
        if STORAGE not in module.parents
        for name in _imports(module)
        if "storage.local" in name or name.endswith("LocalDiskStorage")
    }

    assert offenders == set(), (
        f"these import the concrete backend instead of the protocol: {sorted(offenders)}"
    )


def test_the_package_exports_the_protocol_and_the_factory() -> None:
    """What a caller is meant to reach for has to be the obvious import.

    Asserted against the public surface rather than against the imports in
    ``__init__.py``: the factory is defined there rather than re-exported, and
    a test that looked only at imports would miss it — as the first version of
    this one did.
    """
    import tamra.storage

    assert {"StorageBackend", "get_storage"} <= set(tamra.storage.__all__)
    assert "LocalDiskStorage" not in tamra.storage.__all__


def test_the_factory_returns_something_satisfying_the_protocol() -> None:
    """A caller asks for storage and gets the protocol, never a named class."""
    from tamra.storage import StorageBackend, get_storage

    assert isinstance(get_storage(), StorageBackend)


def test_the_factory_uses_the_configured_root(tmp_path: Path) -> None:
    import os

    from tamra.core.config import get_settings
    from tamra.storage import get_storage

    os.environ["TAMRA_STORAGE_PATH"] = str(tmp_path)
    get_settings.cache_clear()
    get_storage.cache_clear()
    try:
        assert get_storage()._root == tmp_path  # type: ignore[attr-defined]
    finally:
        os.environ.pop("TAMRA_STORAGE_PATH", None)
        get_settings.cache_clear()
        get_storage.cache_clear()
