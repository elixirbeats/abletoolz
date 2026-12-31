"""Sonic Charge patch paths: Synplant 1 and Microtonic 2 states name the files their parts came from."""

from __future__ import annotations

import pathlib
import struct
import zlib
from collections.abc import Callable

import pytest

from abletoolz.plugins.identity.ids import Vst2Id
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.plugin_map import FilePaths, FileRef

SYNPLANT, MICROTONIC, MICROTONIC_MULTI = 1316311888, 1316310356, 1316310381

PATCH = "C:\\Plugins\\Synplant\\Patches\\Basses\\XX Field.synp"
OTHER_PATCH = "C:\\Plugins\\Synplant\\Patches\\Pads\\XX Quartet.synp"
PROGRAM = "C:\\Plugins\\Microtonic Programs\\XX Coat (90).mtpg"
KICK = "C:\\Plugins\\Microtonic Drum Patches\\Bass Drum Patches\\XX BD Tone.mtdp"
HAT = "C:\\Plugins\\Microtonic Drum Patches\\Hi-hats\\XX CH \u00e9t\u00e9.mtdp"


def file_paths(unique_id: int) -> FilePaths:
    plugin_map = CATALOG.find(Vst2Id(unique_id))
    assert plugin_map is not None and plugin_map.file_paths is not None
    return plugin_map.file_paths


def _utf32(text: str) -> bytes:
    return struct.pack("<I", len(text)) + text.encode("utf-32-le")


def synplant(paths: dict[int, str], *, version: int = 154) -> bytes:
    """A Synplant 1 state of 16 programs, program ``i`` loaded from ``paths[i]`` where given."""
    body = b"dniW01OC" + struct.pack("<II", version, 16)
    for index in range(16):
        body += b"\x10\xa5\xce\x91" + struct.pack("<I", 2) + _utf32(f"XX Program {index}")
        body += _utf32(paths.get(index, "")) + bytes(range(245))
    midi = b"SynplantMIDIConfig: {\nPitchWheelRange: 12\n}\n"
    body += struct.pack("<I", len(midi)) + midi + bytes(24)
    return b"\x18\xcf\x88\xc3" + struct.pack("<I", zlib.crc32(body)) + body


def _counted(text: bytes) -> bytes:
    return struct.pack(">I", len(text)) + text


def _drum(path: str) -> bytes:
    head = b"\xed\xdc\xd1\x05" + _counted(b"XX Drum") + b"\x01" + struct.pack(">I", len(path))
    return head + path.encode("utf-16-be") + bytes(96)


def microtonic(program: str, drums: dict[int, str], *, trailer: int = 246) -> bytes:
    """A Microtonic 2 state of 8 programs; the first loaded from ``program`` with drum ``i`` from ``drums[i]``."""
    state = b"\xed\xdb\x81\xa3" + struct.pack(">I", 8)
    for index in range(8):
        path = program if index == 0 else ""
        state += b"\xed\xdd\x51\xd2" + _counted(b"XX Coat") + b"\x01" + struct.pack(">f", 172.0) + b"\x01"
        state += _counted(path.encode("latin-1")) + bytes(56)
        for channel in range(8):
            state += _drum(drums.get(channel, "") if index == 0 else "")
        state += bytes(647)
    return state + b"\xff" * trailer


def test_synplant_reads_every_program_path_once_in_program_order() -> None:
    state = synplant({0: PATCH, 3: OTHER_PATCH, 9: PATCH})
    assert file_paths(SYNPLANT).read(state) == (FileRef(PATCH, "patch"), FileRef(OTHER_PATCH, "patch"))


def test_synplant_with_no_paths_names_nothing() -> None:
    assert file_paths(SYNPLANT).read(synplant({})) == ()


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(lambda s: s[:4] + b"\x00\x00\x00\x00" + s[8:], id="checksum"),
        pytest.param(lambda s: s[:-300], id="truncated"),
        pytest.param(lambda s: b"\x00" + s[1:], id="magic"),
    ],
)
def test_synplant_outside_the_measured_layout_names_nothing(broken: Callable[[bytes], bytes]) -> None:
    assert file_paths(SYNPLANT).read(broken(synplant({0: PATCH}))) == ()


def test_another_synplant_layout_version_names_nothing() -> None:
    assert file_paths(SYNPLANT).read(synplant({0: PATCH}, version=155)) == ()


@pytest.mark.parametrize("unique_id", [MICROTONIC, MICROTONIC_MULTI])
def test_microtonic_reads_the_program_and_each_drum_path(unique_id: int) -> None:
    state = microtonic(PROGRAM, {0: KICK, 2: HAT, 5: KICK})
    expected = (FileRef(PROGRAM, "program"), FileRef(KICK, "drum"), FileRef(HAT, "drum"))
    assert file_paths(unique_id).read(state) == expected


def test_microtonic_outside_the_measured_layout_names_nothing() -> None:
    assert file_paths(MICROTONIC).read(microtonic(PROGRAM, {0: KICK}, trailer=245)) == ()
    assert file_paths(MICROTONIC).read(microtonic(PROGRAM, {0: KICK})[:-400]) == ()


@pytest.mark.parametrize("unique_id", [SYNPLANT, MICROTONIC, MICROTONIC_MULTI])
def test_patch_paths_are_never_rewritten(unique_id: int) -> None:
    paths = file_paths(unique_id)
    state = synplant({0: PATCH}) if unique_id == SYNPLANT else microtonic(PROGRAM, {0: KICK})
    (ref, *_) = paths.read(state)
    assert not paths.rewrites
    with pytest.raises(StateTransformError):
        paths.rewrite(state, ref, pathlib.Path("C:/elsewhere/x.synp"))


def test_the_catalog_indexes_the_legacy_patch_suffixes() -> None:
    assert {".synp", ".mtpg", ".mtdp"} <= CATALOG.file_suffixes()
