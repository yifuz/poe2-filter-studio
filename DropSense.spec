from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

root = Path(SPECPATH)
data = root / "data"
icon_file = root / "assets/app.ico"
markets = sorted(p for p in (data / "cache").glob("market_*.json") if not p.name.endswith(".prev.json"))
bases = sorted(p for p in (data / "cache").glob("bases_*.json") if not p.name.endswith(".prev.json"))
if not markets:
    raise ValueError("Run python cli.py fetch-market before packaging")

assets = [(str(root / "app/static"), "app/static")]
if icon_file.is_file():
    assets.append((str(icon_file), "assets"))
assets += [(str(data / name), "data") for name in
           ("template_bundle.json", "policy.default.json", "i18n_items_zh_tw.json", "base_icons.json", "pickup_tiers.json", "NeverSink-LICENSE.txt")]
assets += [(str(path), "data/cache") for path in markets + bases]
assets += collect_data_files("certifi")
assets += collect_data_files("webview")
assets += collect_data_files("clr_loader")
assets += collect_data_files("pythonnet")
hidden = ["starlette", "httpx", "httpcore", "pydantic", "pydantic_core", "certifi",
          "h11", "anyio._backends._asyncio", "anyio._core._eventloop",
          "webview", "webview.platforms.edgechromium", "webview.platforms.winforms",
          "clr_loader", "pythonnet", "cffi", "bottle", "proxy_tools"]
hidden += collect_submodules("uvicorn")
hidden += collect_submodules("webview")
a = Analysis([str(root / "launcher.py")], pathex=[str(root)], datas=assets, hiddenimports=hidden)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="DropSense",
    icon=str(icon_file) if icon_file.is_file() else None,
    console=False,
    upx=False,
)
