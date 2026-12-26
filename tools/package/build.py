"""Package the game as a folder players can unzip and run, without installing Python.

    python tools/package/build.py                    build for this system -> dist/XianqiChaos-<system>.zip / .tar.gz
    python tools/package/build.py --runtime          program only, no assets (what the GitHub job uploads)
    python tools/package/build.py --assemble FILE    add the assets to a program built on another system

PyInstaller only builds for the system it runs on, so the macOS and Linux programs come from
.github/workflows/package.yml. The assets are the same everywhere and are added afterwards.
Needs: pip install pyinstaller
"""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
import tarfile
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
WORK = os.path.join(ROOT, "build")
APP = "XianqiChaos"
SKIP_ASSETS = {"blender"}          # editing sources, never read by the game


def system_tag() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "mac-apple-silicon" if platform.machine() == "arm64" else "mac-intel"
    return "linux"


def make_icon() -> str:
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((8, 8, 504, 504), fill=(74, 24, 14, 255))
    d.ellipse((26, 26, 486, 486), fill=(178, 52, 30, 255), outline=(232, 190, 110, 255), width=12)
    d.ellipse((58, 58, 454, 454), outline=(232, 190, 110, 255), width=5)
    font = ImageFont.truetype(os.path.join(ROOT, "assets", "fonts", "NotoSerifCJK-Bold.ttc"), 270)
    d.text((256, 256), "帥", font=font, fill=(250, 226, 170, 255), anchor="mm")
    os.makedirs(WORK, exist_ok=True)
    path = os.path.join(WORK, "icon.ico")
    im.save(path, sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
    return path


def build_program() -> str:
    """Run PyInstaller; returns the folder holding the program."""
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--name", APP,
           "--distpath", os.path.join(WORK, "program"), "--workpath", os.path.join(WORK, "work"), "--specpath", WORK,
           "--paths", os.path.join(ROOT, "src"), "--collect-submodules", "xianqi",
           "--collect-all", "raylib", "--collect-all", "pyray",
           "--hidden-import", "_cffi_backend", "--hidden-import", "enet"]
    for name in ("tkinter", "pytest", "IPython", "matplotlib"):
        cmd += ["--exclude-module", name]
    if sys.platform == "win32":
        cmd += ["--windowed", "--icon", make_icon()]
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
    subprocess.run(cmd + [os.path.join(ROOT, "main.py")], check=True, cwd=ROOT, env=env)
    folder = os.path.join(WORK, "program", APP)
    exe = os.path.join(folder, APP + (".exe" if sys.platform == "win32" else ""))
    subprocess.run([exe, "--check"], check=True, timeout=120)
    return folder


def asset_files():
    """(path on disk, path inside the package) of everything added next to the program."""
    base = os.path.join(ROOT, "assets")
    for folder, dirs, files in os.walk(base):
        if folder == base:
            dirs[:] = [d for d in dirs if d not in SKIP_ASSETS]
        dirs.sort()
        for f in sorted(files):
            full = os.path.join(folder, f)
            yield full, os.path.relpath(full, ROOT).replace(os.sep, "/")
    yield os.path.join(HERE, "HOW_TO_PLAY.txt"), "HOW_TO_PLAY.txt"


def pack_zip(program: str, out: str) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for folder, _dirs, files in os.walk(program):
            for f in files:
                full = os.path.join(folder, f)
                z.write(full, f"{APP}/" + os.path.relpath(full, program).replace(os.sep, "/"))
        for full, name in asset_files():
            z.write(full, f"{APP}/{name}")


def pack_runtime(program: str, out: str) -> None:
    with tarfile.open(out, "w:gz") as t:       # tar keeps the run permission and links that zip loses
        t.add(program, APP)


def assemble(runtime: str, out: str) -> None:
    def plain(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.mode, info.uid, info.gid, info.uname, info.gname = 0o644, 0, 0, "", ""
        return info

    with tarfile.open(runtime, "r:gz") as src, tarfile.open(out, "w:gz", compresslevel=6) as dst:
        for m in src:
            dst.addfile(m, src.extractfile(m) if m.isreg() else None)
        for full, name in asset_files():
            info = plain(dst.gettarinfo(full, f"{APP}/{name}"))
            with open(full, "rb") as fh:
                dst.addfile(info, fh)


def assemble_zip(runtime: str, out: str) -> None:
    with tarfile.open(runtime, "r:gz") as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as dst:
        for m in src:
            if m.isreg():
                fh = src.extractfile(m)
                if fh is not None:
                    dst.writestr(m.name.replace("\\", "/"), fh.read())
        for full, name in asset_files():
            dst.write(full, f"{APP}/{name}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runtime", action="store_true")
    ap.add_argument("--assemble", metavar="FILE")
    args = ap.parse_args()
    os.makedirs(DIST, exist_ok=True)
    if args.assemble:
        base = os.path.basename(args.assemble).replace("-program", "")
        if "windows" in base and base.endswith(".tar.gz"):
            out = os.path.join(DIST, base[:-len(".tar.gz")] + ".zip")
            assemble_zip(args.assemble, out)
        else:
            out = os.path.join(DIST, base)
            assemble(args.assemble, out)
    else:
        program = build_program()
        name = os.path.join(DIST, f"{APP}-{system_tag()}")
        if args.runtime:
            out = name + "-program.tar.gz"
            pack_runtime(program, out)
        elif sys.platform == "win32":
            out = name + ".zip"
            pack_zip(program, out)
        else:
            tmp = os.path.join(WORK, "program.tar.gz")
            pack_runtime(program, tmp)
            out = name + ".tar.gz"
            assemble(tmp, out)
    print(f"{out}  {os.path.getsize(out) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
