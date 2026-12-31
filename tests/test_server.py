import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from app import server
from app.storage import read


class Server(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.local = self.root / "local_settings.json"
        self.enterContext(patch.object(server, "LOCAL", self.local))
        self.enterContext(patch.object(server, "ROOT", self.root))
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=server.app), base_url="http://127.0.0.1:8765"
            )
        )

    async def test_write_and_audio(self):
        r = await self.client.post(
            "/api/settings", json={"game_dir": str(self.root), "POESESSID": "test-only"}
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(read(self.local)["POESESSID"], "test-only")
        state = await self.client.get("/api/state")
        self.assertNotIn("test-only", state.text)
        self.assertTrue(state.json()["has_session"])
        sounds = self.root / "音效"
        sounds.mkdir()
        (sounds / "测试.mp3").write_bytes(b"test")
        self.assertEqual((await self.client.get("/api/audio/测试.mp3")).content, b"test")
        self.assertEqual((await self.client.get("/api/audio/local_settings.json")).status_code, 404)
        out = self.root / server.FILENAME
        out.write_bytes(b"previous")
        self.assertEqual((await self.client.post("/api/export", json={})).status_code, 200)
        self.assertEqual(next((self.root / "backups").glob("*")).read_bytes(), b"previous")
        self.assertEqual(out.read_bytes(), (await self.client.get("/api/export")).content)

    async def test_reject_invalid_requests(self):
        r = await self.client.post("/api/policy", json={"min_chaos": -3})
        self.assertEqual(r.status_code, 422)
        r = await self.client.post(
            "/api/settings", json={}, headers={"Origin": "https://unrelated.example"}
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(self.local.exists())
