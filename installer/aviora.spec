# PyInstaller: priečinok s Aviora.exe, z ktorého inštalačka spraví jeden súbor.
import os
from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo

root = os.path.dirname(SPECPATH)
version = os.environ["AVIORA_VERSION"]
numbers = tuple(int(x) for x in (version + ".0.0.0").split(".")[:4])
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("041B04B0", [StringStruct("FileDescription", "Aviora"), StringStruct("ProductName", "Aviora"), StringStruct("FileVersion", version),
                                                   StringStruct("ProductVersion", version), StringStruct("OriginalFilename", "Aviora.exe")])]),
          VarFileInfo([VarStruct("Translation", [0x41B, 1200])])])
a = Analysis([os.path.join(root, "app", "main.py")], pathex=[root],
             datas=[(os.path.join(root, "places", "*.json"), "places"), (os.path.join(root, "languages", "*.json"), "languages"), (os.path.join(root, "frontend"), "frontend"),
                   (os.path.join(root, "docs", "changelog.json"), "docs"), (os.path.join(root, "docs", "terms.*.md"), "docs")],
             hiddenimports=["server.server", "server.accounts", "account.account", "account.sync", "desktop.window", "desktop.splash", "desktop.notice", "desktop.sounds", "webview.platforms.winforms", "clr"],
             excludes=["tkinter", "unittest", "pydoc", "tests", "PIL", "numpy", "setuptools", "pip", "webview.platforms.qt", "webview.platforms.gtk", "webview.platforms.cocoa"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Aviora", icon=os.path.join(root, "frontend", "img", "aviora.ico"), version=info, console=False, upx=False)
COLLECT(exe, a.binaries, a.datas, upx=False, name="Aviora")
