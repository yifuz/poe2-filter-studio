import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app import storage


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.bundle = self.root / "bundle"
        self.runtime = self.root / "portable"
        self.env = {"POE2_STUDIO_DATA_DIR": str(self.runtime)}
        self.system = SimpleNamespace(frozen=True, _MEIPASS=str(self.bundle),
                                      executable=str(self.root / "studio.exe"))

    def test_source_and_override(self):
        repo = Path(storage.__file__).resolve().parents[1]
        self.assertEqual(storage.resolve_roots(SimpleNamespace(), {}), (repo, repo))
        self.assertEqual(storage.resolve_roots(SimpleNamespace(), self.env), (repo, self.runtime))

    def test_frozen_and_override(self):
        self.assertEqual(storage.resolve_roots(self.system, {}), (self.bundle, self.root / "dropsense_data"))
        (self.root / "poe2_filter_data").mkdir()
        self.assertEqual(storage.resolve_roots(self.system, {}), (self.bundle, self.root / "poe2_filter_data"))
        self.assertEqual(storage.resolve_roots(self.system, self.env), (self.bundle, self.runtime))

    def test_bootstrap_without_personal_data_or_overwrites(self):
        src, dst = self.bundle / "data", self.runtime / "data"
        storage.save(src / "policy.default.json", {"min_chaos": 0.5})
        storage.save(src / "policy.json", {"min_chaos": 3})
        storage.save(src / "cache/market_test.json", {"price": 11})
        storage.save(src / "cache/bases_test.json", {"price": 21})
        storage.bootstrap(self.bundle, self.runtime)
        self.assertEqual(storage.read(dst / "policy.json"), {"min_chaos": 0.5})
        self.assertEqual(storage.read(dst / "cache/market_test.json"), {"price": 11})
        self.assertEqual(storage.read(dst / "cache/bases_test.json"), {"price": 21})
        storage.save(dst / "cache/bases_test.json", {"price": 42})
        storage.save(dst / "policy.json", {"min_chaos": 1})
        storage.save(dst / "cache/market_test.json", {"price": 12})
        storage.save(src / "cache/market_other.json", {})
        storage.bootstrap(self.bundle, self.runtime)
        self.assertEqual(storage.read(dst / "policy.json"), {"min_chaos": 1})
        self.assertEqual(storage.read(dst / "cache/market_test.json"), {"price": 12})
        self.assertFalse((dst / "cache/market_other.json").exists())
        self.assertEqual(storage.read(dst / "cache/bases_test.json"), {"price": 42})

    def test_runtime_overrides(self):
        with patch.object(storage, "BUNDLE_ROOT", self.bundle):
            for key in ("I18N", "TEMPLATE"):
                path = self.runtime / "data" / getattr(storage, key).name
                with patch.object(storage, key, path):
                    storage.save(self.bundle / "data" / path.name, {"origin": "bundle"})
                    self.assertEqual(storage.read(path)["origin"], "bundle")
                    storage.save(path, {"origin": "runtime"})
                    self.assertEqual(storage.read(path)["origin"], "runtime")
