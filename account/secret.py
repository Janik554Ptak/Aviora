"""Zašifrovanie prihlásenia. Kľúč drží Windows, prečítať ho vie iba ten istý používateľ na tom istom počítači (DPAPI)."""
import base64
import ctypes
from ctypes import wintypes

crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
kernel.LocalFree.argtypes = [ctypes.c_void_p]


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _run(function, raw):
    source, result = _Blob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char))), _Blob()
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):  # 1 = nič sa človeka nepýta
        raise ValueError("Windows údaj neprečítal")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def lock(text):
    return base64.b64encode(_run(crypt.CryptProtectData, text.encode())).decode()


def unlock(text):
    """Údaj z iného počítača alebo poškodený vyvolá ValueError."""
    return _run(crypt.CryptUnprotectData, base64.b64decode(text)).decode()
