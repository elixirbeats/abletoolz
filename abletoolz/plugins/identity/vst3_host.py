"""A VST3 plugin's own list of its parameters, asked of the plugin itself.

Just enough of a VST3 host to read that list: load the module, take its
factory, create the audio class with the class id a set stores, get its edit
controller, and ask ``IEditController`` for every parameter's id, title, step
count, flags and range in the plugin's own units. Windows and macOS, over
ctypes.

It runs as its own process -- ``python -m abletoolz.plugins.identity.vst3_host
MODULE F0 F1 F2 F3`` prints the list as JSON -- because a third-party binary
that crashes or hangs while loading must cost that one plugin, never the run.
:mod:`abletoolz.plugins.identity.vst3_parameters` is what calls it.

Measured 2026-10-24 on FabFilter Pro-C 2, Pro-L 2 and Pro-G: the ranges read
here are the ones Live writes into a device's parameter slots (Pro-C 2's Style
0 to 7, Threshold -60 to 0, Output Level -1 to 1).
"""

from __future__ import annotations

import ctypes
import json
import pathlib
import struct
import sys
import uuid
from collections.abc import Callable
from ctypes import (
    POINTER,
    byref,
    c_bool,
    c_char,
    c_char_p,
    c_double,
    c_int32,
    c_long,
    c_ubyte,
    c_uint16,
    c_uint32,
    c_void_p,
    c_wchar,
)
from typing import Any

_RESULT = c_int32  # tresult: 0 is kResultOk
_TUID = c_char * 16
# On Windows VST3 is COM-compatible (little-endian GUIDs, UTF-16 wchar_t); on
# macOS/Linux TUIDs are big-endian and TChar is 16-bit UTF-16 (not 32-bit wchar_t).
if sys.platform == "win32":
    _FUNCTYPE = ctypes.WINFUNCTYPE
    _STRING128 = c_wchar * 128
else:
    _FUNCTYPE = ctypes.CFUNCTYPE
    _STRING128 = c_uint16 * 128


def _iid(text: str) -> bytes:
    """An interface id in this platform's VST3 TUID byte order."""
    parsed = uuid.UUID(text)
    return parsed.bytes_le if sys.platform == "win32" else parsed.bytes


def _decode_string128(field: str | ctypes.Array[c_uint16]) -> str:
    """A ``String128`` field as text: ctypes decodes a Windows wchar_t array, elsewhere it holds UTF-16 code units."""
    if isinstance(field, str):
        return field
    return bytes(field).decode("utf-16-le").split("\x00", 1)[0]


_IID_I_COMPONENT = _iid("E831FF31-F2D5-4301-928E-BBEE25697802")
_IID_I_EDIT_CONTROLLER = _iid("DCD7BBE3-7742-448D-A874-AACC979C759E")
_IID_I_CONNECTION_POINT = _iid("70A4156F-6E6E-4026-9891-48BFAA60D8D1")
_IID_I_HOST_APPLICATION = _iid("58E595CC-DB2D-4969-8B6A-AF8C36A664E5")
_IID_F_UNKNOWN = _iid("00000000-0000-0000-C000-000000000046")

_AUDIO_MODULE_CLASS = b"Audio Module Class"

FLAG_NAMES = {
    0x1: "can_automate",
    0x2: "read_only",
    0x4: "wrap_around",
    0x8: "list",
    0x10: "hidden",
    0x8000: "program_change",
    0x10000: "bypass",
}
"""``ParameterInfo::ParameterFlags``, by the names this module reports them under."""


class _ClassInfo(ctypes.Structure):
    # Raw bytes, not c_char: a c_char array reads only up to its first NUL, and class ids hold them.
    _fields_ = [  # type: ignore[mutable-override]  # ctypes declares a structure by assigning _fields_ a list
        ("cid", c_ubyte * 16),
        ("cardinality", c_int32),
        ("category", c_char * 32),
        ("name", c_char * 64),
    ]


class _ParameterInfo(ctypes.Structure):
    _fields_ = [  # type: ignore[mutable-override]  # ctypes declares a structure by assigning _fields_ a list
        ("id", c_uint32),
        ("title", _STRING128),
        ("short_title", _STRING128),
        ("units", _STRING128),
        ("step_count", c_int32),
        ("default_normalized", c_double),
        ("unit_id", c_int32),
        ("flags", c_int32),
    ]


def _method(obj: c_void_p, index: int, restype: Any, *argtypes: Any) -> Callable[..., Any]:
    """The ``index``th virtual method of a COM-style object, bound to it."""
    vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
    function = _FUNCTYPE(restype, c_void_p, *argtypes)(vtable[index])
    return lambda *args: function(obj, *args)


# A host context for plugins that refuse to initialize without one: an
# IHostApplication that names itself and creates nothing.
_QUERY = _FUNCTYPE(_RESULT, c_void_p, _TUID, POINTER(c_void_p))
_COUNT = _FUNCTYPE(c_uint32, c_void_p)
_NAME = _FUNCTYPE(_RESULT, c_void_p, POINTER(_STRING128))
_CREATE = _FUNCTYPE(_RESULT, c_void_p, _TUID, _TUID, POINTER(c_void_p))


class _HostTable(ctypes.Structure):
    _fields_ = [  # type: ignore[mutable-override]  # ctypes declares a structure by assigning _fields_ a list
        ("query", _QUERY),
        ("add_ref", _COUNT),
        ("release", _COUNT),
        ("name", _NAME),
        ("create", _CREATE),
    ]


class _Host(ctypes.Structure):
    _fields_ = [  # type: ignore[mutable-override]  # ctypes declares a structure by assigning _fields_ a list
        ("table", POINTER(_HostTable)),
    ]


def _query(this: int, iid: Any, out: Any) -> int:
    if bytes(iid) in (_IID_I_HOST_APPLICATION, _IID_F_UNKNOWN):
        out[0] = this
        return 0
    out[0] = None
    return -1


def _host_name(this: int, out: Any) -> int:
    if sys.platform == "win32":
        out.contents.value = "abletoolz"
    else:
        encoded = "abletoolz\x00".encode("utf-16-le")
        ctypes.memmove(out, encoded, len(encoded))
    return 0


_HOST_TABLE = _HostTable(
    _QUERY(_query), _COUNT(lambda this: 1), _COUNT(lambda this: 1), _NAME(_host_name), _CREATE(lambda *args: -1)
)
_HOST = _Host(ctypes.pointer(_HOST_TABLE))


def _connect(component: c_void_p, controller: c_void_p) -> None:
    """Join a component and its separate controller the way a host does, through IConnectionPoint.

    A JUCE plugin's controller learns its parameters over this connection and
    lists none without it (measured on ValhallaShimmer and Ghz Tupe 3).
    """
    points = []
    for unknown in (component, controller):
        point = c_void_p()
        query = _method(unknown, 0, _RESULT, _TUID, POINTER(c_void_p))
        if query(_TUID.from_buffer_copy(_IID_I_CONNECTION_POINT), byref(point)) != 0:
            return
        points.append(point)
    _method(points[0], 3, _RESULT, c_void_p)(points[1])
    _method(points[1], 3, _RESULT, c_void_p)(points[0])


def class_id(uid_fields: tuple[int, int, int, int]) -> bytes:
    """The 16 byte class id a factory names, from the four signed fields a set stores.

    Live writes the class GUID as four big-endian 32 bit words; Windows lays the
    same GUID out little-endian. Measured on Pro-C 2: the factory's
    ``e315f479e7c80748...`` is the set's ``(2046039523, -924366841, ...)``.
    """
    return uuid.UUID(bytes=struct.pack(">iiii", *uid_fields)).bytes_le


def _module_file(path: pathlib.Path) -> pathlib.Path:
    """The binary inside a ``.vst3``: the file itself, or the bundle's platform binary."""
    if path.is_file():
        return path
    if sys.platform == "darwin":
        binaries = path / "Contents" / "MacOS"
        inner = binaries / path.stem
        return inner if inner.exists() else next(binaries.iterdir())
    else:
        binaries = path / "Contents" / "x86_64-win"
        inner = binaries / path.name
        return inner if inner.exists() else next(binaries.glob("*.vst3"))


def _load_library(path: pathlib.Path) -> ctypes.CDLL:
    """The module's binary, loaded and initialized the way this platform's VST3 hosts do."""
    binary = _module_file(path)
    if sys.platform == "win32":
        library = ctypes.WinDLL(str(binary))
        if hasattr(library, "InitDll"):
            library.InitDll()
        return library
    elif sys.platform == "darwin":
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFURLCreateFromFileSystemRepresentation.restype = c_void_p
        cf.CFURLCreateFromFileSystemRepresentation.argtypes = [c_void_p, c_char_p, c_long, c_bool]
        cf.CFBundleCreate.restype = c_void_p
        cf.CFBundleCreate.argtypes = [c_void_p, c_void_p]
        raw_path = str(path).encode("utf-8")
        url = cf.CFURLCreateFromFileSystemRepresentation(None, raw_path, len(raw_path), True)
        bundle = cf.CFBundleCreate(None, url)
        if bundle is None:
            raise OSError(f"{path.name} is not a bundle macOS can open")
        library = ctypes.CDLL(str(binary))
        if hasattr(library, "bundleEntry"):
            library.bundleEntry.argtypes = [c_void_p]
            library.bundleEntry.restype = c_bool
            if not library.bundleEntry(bundle):
                raise OSError(f"{path.name} would not initialize")
        return library
    else:
        raise OSError("reading a VST3's parameters is only implemented on Windows and macOS")


def _controller(path: pathlib.Path, uid_fields: tuple[int, int, int, int]) -> c_void_p:
    """The edit controller of the class ``uid_fields`` names in the module at ``path``, initialized."""
    library = _load_library(path)
    get_factory = library.GetPluginFactory
    get_factory.restype = c_void_p
    factory = c_void_p(get_factory())
    count_classes = _method(factory, 4, c_int32)
    class_info = _method(factory, 5, _RESULT, c_int32, POINTER(_ClassInfo))
    create = _method(factory, 6, _RESULT, _TUID, _TUID, POINTER(c_void_p))

    wanted = class_id(uid_fields) if sys.platform == "win32" else struct.pack(">iiii", *uid_fields)
    for index in range(count_classes()):
        info = _ClassInfo()
        class_info(index, byref(info))
        if info.category == _AUDIO_MODULE_CLASS and bytes(info.cid) == wanted:
            break
    else:
        raise LookupError(f"{path.name} has no audio class {wanted.hex()}")

    component = c_void_p()
    if create(_TUID.from_buffer_copy(wanted), _TUID.from_buffer_copy(_IID_I_COMPONENT), byref(component)) != 0:
        raise RuntimeError(f"{path.name} would not create its component")
    _method(component, 3, _RESULT, c_void_p)(ctypes.addressof(_HOST))  # IPluginBase::initialize

    controller = c_void_p()
    # A single-component plugin is its own controller; the rest name a controller class.
    query = _method(component, 0, _RESULT, _TUID, POINTER(c_void_p))
    if query(_TUID.from_buffer_copy(_IID_I_EDIT_CONTROLLER), byref(controller)) != 0:
        controller_class = _TUID()
        _method(component, 5, _RESULT, _TUID)(controller_class)  # IComponent::getControllerClassId
        if create(controller_class, _TUID.from_buffer_copy(_IID_I_EDIT_CONTROLLER), byref(controller)) != 0:
            raise RuntimeError(f"{path.name} would not create its edit controller")
        _method(controller, 3, _RESULT, c_void_p)(ctypes.addressof(_HOST))
        _connect(component, controller)
    return controller


def read_parameters(path: pathlib.Path, uid_fields: tuple[int, int, int, int]) -> list[dict[str, object]]:
    """Every parameter of the class ``uid_fields`` names in the module at ``path``, in the plugin's order."""
    controller = _controller(path, uid_fields)
    count = _method(controller, 8, c_int32)
    parameter_info = _method(controller, 9, _RESULT, c_int32, POINTER(_ParameterInfo))
    to_plain = _method(controller, 12, c_double, c_uint32, c_double)  # normalizedParamToPlain
    parameters: list[dict[str, object]] = []
    for index in range(count()):
        parameter = _ParameterInfo()
        parameter_info(index, byref(parameter))
        parameters.append(
            {
                "id": parameter.id,
                "title": _decode_string128(parameter.title),
                "steps": parameter.step_count,
                "flags": [name for bit, name in FLAG_NAMES.items() if parameter.flags & bit],
                "minimum": to_plain(parameter.id, 0.0),
                "maximum": to_plain(parameter.id, 1.0),
                "default": to_plain(parameter.id, parameter.default_normalized),
            }
        )
    return parameters


def plain_values(
    path: pathlib.Path, uid_fields: tuple[int, int, int, int], values: dict[int, list[float]]
) -> dict[int, list[float]]:
    """``values``, normalized values by parameter id, in the plugin's own units: what Live stores a VST3's in."""
    to_plain = _method(_controller(path, uid_fields), 12, c_double, c_uint32, c_double)  # normalizedParamToPlain
    return {parameter: [to_plain(parameter, value) for value in listed] for parameter, listed in values.items()}


if __name__ == "__main__":
    # MODULE F0 F1 F2 F3 lists the parameters; with "plain" after, converts the {id: [normalized]} read from stdin.
    module, fields = pathlib.Path(sys.argv[1]), (int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]))
    if sys.argv[6:] == ["plain"]:
        asked = {int(key): [float(v) for v in listed] for key, listed in json.load(sys.stdin).items()}
        print(json.dumps(plain_values(module, fields, asked)), flush=True)
    else:
        print(json.dumps(read_parameters(module, fields)), flush=True)
    # Some plugins (Prophet-5 V) hang in their DLL detach, which even os._exit runs; the answer is out, so skip it.
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = c_void_p
        kernel32.TerminateProcess(c_void_p(kernel32.GetCurrentProcess()), 0)
