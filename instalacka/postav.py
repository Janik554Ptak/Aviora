"""Postaví Aviora-Setup.exe.

python postav.py <cesta k ISCC.exe z Inno Setup> <pracovný priečinok> <kam uložiť Aviora-Setup.exe>
Treba Python 3.13 s balíkmi z app/requirements.txt a s PyInstallerom."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from app.version import VERSION  # noqa: E402

iscc, work, output = (os.path.abspath(p) for p in sys.argv[1:4])

subprocess.run([sys.executable, "-m", "PyInstaller", os.path.join(HERE, "..", "installer", "aviora.spec"), "--noconfirm", "--log-level", "WARN",
                "--distpath", os.path.join(work, "dist"), "--workpath", os.path.join(work, "build")], check=True, env=dict(os.environ, AVIORA_VERSION=VERSION))
subprocess.run([iscc, "/Qp", "/DVersion=" + VERSION, "/DRoot=" + os.path.dirname(HERE), "/DBuild=" + os.path.join(work, "dist", "Aviora"),
                "/DOutput=" + output, os.path.join(HERE, "..", "installer", "aviora.iss")], check=True)
print("Hotovo:", os.path.join(output, "Aviora-Setup.exe"), "%.1f MB" % (os.path.getsize(os.path.join(output, "Aviora-Setup.exe")) / 1e6))
