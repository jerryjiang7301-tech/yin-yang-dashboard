"""Make the interpreter's bundled distrust list reachable in frozen apps."""
import ssl
import sys
from pathlib import Path

bundle = Path(getattr(sys, "_MEIPASS", "")) / "assets" / "runtime_ssl"
if (bundle / "codex-rejected-cas.pem").is_file():
    ssl.__file__ = str(bundle / "ssl.py")
