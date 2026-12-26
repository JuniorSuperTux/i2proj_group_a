"""Compile pyenet from source into the running Python (Windows, macOS and Linux), then test it.

    python tools/package/compile_enet.py

pyenet's published source holds only the wrapper (enet.pyx), not the ENet C library, so
`pip install pyenet` fails wherever there is no ready-made wheel (macOS, or Python 3.13+).
Needs: git, a C compiler, and pip install setuptools "Cython>=3.1".
"""

import glob
import hashlib
import io
import os
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import urllib.request

WRAPPER = ("https://files.pythonhosted.org/packages/48/07/"
           "0d43c9107e92e7c44d9ef1c1d55699d207e3ac3118c69a314a77942e25e0/pyenet-1.3.17.tar.gz")
WRAPPER_SHA256 = "80e1960f3b497ee601d609da91dc073c2bba8e7f05528b67206b8aa0ce4f1a6a"
ENET = "https://github.com/lsalzman/enet"
ENET_TAG, ENET_COMMIT = "v1.3.17", "e0e7045b7e056b454b5093cb34df49dc4cee0bee"

TEST = """
import enet
host = enet.Host(enet.Address(b"127.0.0.1", 47999), 1, 2, 0, 0)
guest = enet.Host(None, 1, 2, 0, 0)
peer = guest.connect(enet.Address(b"127.0.0.1", 47999), 2)
got = None
for _ in range(300):
    if guest.service(5).type == enet.EVENT_TYPE_CONNECT:
        peer.send(0, enet.Packet(b"hello", enet.PACKET_FLAG_RELIABLE))
    ev = host.service(5)
    if ev.type == enet.EVENT_TYPE_RECEIVE:
        got = ev.packet.data
        break
assert got == b"hello", got
print("enet works:", enet.__file__)
"""


def main() -> None:
    from Cython.Build import cythonize
    from setuptools import Extension, setup

    data = urllib.request.urlopen(WRAPPER, timeout=60).read()
    if hashlib.sha256(data).hexdigest() != WRAPPER_SHA256:
        raise SystemExit("pyenet download does not match the expected file")
    work = tempfile.mkdtemp(prefix="enet_")
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extract("pyenet-1.3.17/enet.pyx", work, filter="data")
    os.chdir(os.path.join(work, "pyenet-1.3.17"))
    subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", ENET_TAG, ENET, "enet"], check=True)
    head = subprocess.run(["git", "-C", "enet", "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    if head.stdout.strip() != ENET_COMMIT:
        raise SystemExit("ENet source does not match the expected commit")

    if sys.platform == "win32":
        macros = ["WIN32"]
        libraries = ["ws2_32", "winmm"]
    else:
        if sys.platform == "darwin":
            os.environ.setdefault("MACOSX_DEPLOYMENT_TARGET", "12.0")
        macros = ["HAS_POLL", "HAS_FCNTL", "HAS_MSGHDR_FLAGS", "HAS_SOCKLEN_T"]
        if sys.platform != "darwin":
            macros += ["HAS_GETHOSTBYNAME_R", "HAS_GETHOSTBYADDR_R"]
        libraries = []
    ext = Extension("enet", ["enet.pyx"] + sorted(glob.glob("enet/*.c")), include_dirs=["enet/include"],
                    define_macros=[(m, None) for m in macros], libraries=libraries)
    setup(name="enet",
          ext_modules=cythonize([ext], compiler_directives={"language_level": 2, "legacy_implicit_noexcept": True}),
          script_args=["build_ext", "--build-lib", sysconfig.get_path("platlib")])
    os.chdir(tempfile.gettempdir())          # so the test imports the installed module, not the source folder
    subprocess.run([sys.executable, "-c", TEST], check=True, timeout=60)


if __name__ == "__main__":
    main()
