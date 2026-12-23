"""Read target details from a Windows Shell Link without launching it."""

from __future__ import annotations

import ctypes
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ShortcutDetails:
    """The executable target and baked-in arguments of a Start Menu shortcut."""

    target: str
    arguments: str


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(value: str) -> _GUID:
    return _GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def inspect_shell_link(path: str | Path) -> ShortcutDetails:
    """Resolve a ``.lnk`` target through ``IShellLinkW`` and ``IPersistFile``.

    This reads link metadata only. It never invokes the target or its arguments.
    """
    if sys.platform != "win32":
        raise OSError("Windows Shell Link inspection is unsupported on this platform")
    shortcut_path = Path(path).resolve(strict=True)
    if shortcut_path.suffix.casefold() != ".lnk":
        raise OSError("Only Windows .lnk shortcuts can be inspected")

    ole32 = ctypes.OleDLL("ole32")
    hresult = ctypes.c_int32
    dword = ctypes.c_uint32
    winfunctype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    co_initialize = ole32.CoInitialize
    co_initialize.argtypes = [ctypes.c_void_p]
    co_initialize.restype = hresult
    initialized = co_initialize(None) >= 0

    shell_link = ctypes.c_void_p()
    persist_file = ctypes.c_void_p()
    try:
        co_create = ole32.CoCreateInstance
        co_create.argtypes = [
            ctypes.POINTER(_GUID),
            ctypes.c_void_p,
            dword,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        co_create.restype = hresult
        clsid_shell_link = _guid("00021401-0000-0000-C000-000000000046")
        iid_shell_link = _guid("000214F9-0000-0000-C000-000000000046")
        result = co_create(
            ctypes.byref(clsid_shell_link),
            None,
            1,
            ctypes.byref(iid_shell_link),
            ctypes.byref(shell_link),
        )
        if result < 0 or not shell_link:
            raise OSError(
                "Could not load Windows shortcut metadata "
                f"(0x{result & 0xFFFFFFFF:08X})."
            )

        shell_vtable = ctypes.cast(
            shell_link, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        query_interface = winfunctype(
            hresult,
            ctypes.c_void_p,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )(shell_vtable[0])
        iid_persist_file = _guid("0000010B-0000-0000-C000-000000000046")
        result = query_interface(
            shell_link, ctypes.byref(iid_persist_file), ctypes.byref(persist_file)
        )
        if result < 0 or not persist_file:
            raise OSError("Could not read Windows shortcut metadata.")

        persist_vtable = ctypes.cast(
            persist_file, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        load = winfunctype(hresult, ctypes.c_void_p, ctypes.c_wchar_p, dword)(
            persist_vtable[5]
        )
        result = load(persist_file, str(shortcut_path), 0)
        if result < 0:
            raise OSError(
                "Could not read Windows shortcut metadata "
                f"(0x{result & 0xFFFFFFFF:08X})."
            )

        shell_vtable = ctypes.cast(
            shell_link, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        get_path = winfunctype(
            hresult,
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_int,
            ctypes.c_void_p,
            dword,
        )(shell_vtable[3])
        get_arguments = winfunctype(
            hresult, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int
        )(shell_vtable[10])
        target_buffer = ctypes.create_unicode_buffer(32768)
        args_buffer = ctypes.create_unicode_buffer(32768)
        # SLGP_RAWPATH avoids resolving a moved target while inspecting metadata.
        result = get_path(shell_link, target_buffer, len(target_buffer), None, 4)
        if result < 0 or not target_buffer.value:
            raise OSError("Windows shortcut has no readable executable target.")
        result = get_arguments(shell_link, args_buffer, len(args_buffer))
        if result < 0:
            raise OSError("Windows shortcut arguments could not be read.")
        return ShortcutDetails(target_buffer.value, args_buffer.value)
    finally:
        release_type = winfunctype(hresult, ctypes.c_void_p)
        for pointer in (persist_file, shell_link):
            if pointer:
                vtable = ctypes.cast(
                    pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
                ).contents
                release_type(vtable[2])(pointer)
        if initialized:
            ole32.CoUninitialize()
