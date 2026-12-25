# PyInstaller: priečinok s Aviora.exe, z ktorého inštalačka spraví jeden súbor.
import os
import re
from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo

root = os.path.dirname(SPECPATH)
version = os.environ["AVIORA_VERSION"]
numbers = tuple(int(x) for x in (version + ".0.0.0").split(".")[:4])
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("041B04B0", [StringStruct("FileDescription", "Aviora"), StringStruct("ProductName", "Aviora"), StringStruct("FileVersion", version),
                                                   StringStruct("ProductVersion", version), StringStruct("OriginalFilename", "Aviora.exe")])]),
          VarFileInfo([VarStruct("Translation", [0x41B, 1200])])])
# Bez _wmi si Python verziu Windows zistí priamo. Cez službu WMI to trvalo dlhšie a raz pri tom spadol celý proces.
a = Analysis([os.path.join(root, "app", "main.py")], pathex=[root],
             datas=[(os.path.join(root, "places", "*.json"), "places"), (os.path.join(root, "languages", "*.json"), "languages"), (os.path.join(root, "frontend"), "frontend"),
                   (os.path.join(root, "docs", "changelog.json"), "docs"), (os.path.join(root, "docs", "terms.*.md"), "docs")],
             hiddenimports=["server.server", "server.accounts", "account.account", "account.sync", "desktop.window", "desktop.splash", "desktop.notice", "desktop.sounds", "webview.platforms.winforms", "clr"],
             excludes=["_wmi", "tkinter", "unittest", "pydoc", "tests", "PIL", "numpy", "setuptools", "pip", "webview.platforms.qt", "webview.platforms.gtk", "webview.platforms.cocoa"])
# Knižnice, ktoré sú súčasťou Windows 10 a 11, pribalí iba stavba na GitHube. Priečinky win-arm64 a win-x86 musia ostať, bez nich sa okno neotvorí.
a.binaries = [f for f in a.binaries if not re.match(r"(api-ms-win-.*|ucrtbase)\.dll$", f[0], re.I)]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Aviora", icon=os.path.join(root, "frontend", "img", "aviora.ico"), version=info, console=False, upx=False)
COLLECT(exe, a.binaries, a.datas, upx=False, name="Aviora")
