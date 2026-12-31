"""Sonic Charge's plugins: Synplant 1, Microtonic 2 and the effects.

Synplant and Microtonic save their whole sound in the set, plus the path of the patch file each part was
loaded from. A missing patch file loses no sound, so the paths are only read, to show where a set's sounds
came from, never rewritten.

Synplant 1 (``NuSP``, saved as ``SynplantVST`` and ``SynplantVST.64``), little
endian::

    0    4    magic 18 cf 88 c3
    4    4    CRC-32 of every byte from offset 8 on
    8    8    tag "dniW01OC"
    16   4    layout version, 154
    20   4    program count, 16
    then per program:
         4    tag 10 a5 ce 91
         4    unknown
         4+4n name, a u32 count of UTF-32 characters and the characters
         4+4n path of the .synp the program came from, count 0 for none
         245  the program's genome
    then a u32-counted MIDI settings text and a short trailer.

Microtonic 2 (``NuMT``, ``MicroTonicVST`` and ``MicroTonicVST.64``; Multi is
``NuMm``, ``MicroTonicVSTMulti``, the same layout), big endian::

    0    4    magic ed db 81 a3
    4    4    program count, 8
    then per program:
         4    tag ed dd 51 d2
         4+n  name, a u32 byte count and the text
         1+4+1  a flag, the tempo as a float, a flag
         4+n  path of the .mtpg the program came from, count 0 for none
         56   program parameters
         8 drum channels, each:
              4    tag ed dc d1 05
              4+n  name
              1    a flag
              4+2n path of the .mtdp the drum came from, a u32 count of UTF-16 characters
              96   the drum's parameters
         647  pattern data
    then a 246 byte trailer.

Permut8, Bitspeek and Echobode are mapped by identity; Permut8's VST2 chunk is also recognised.
"""

from __future__ import annotations

import dataclasses
import functools
import io
import pathlib
import struct
import zlib
from collections.abc import Callable
from typing import Literal

from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import VERBATIM, Unseen
from abletoolz.plugins.state.measured import STRUCTURAL_VERBATIM, UNMEASURED, MeasuredState
from abletoolz.plugins.state.plugin_map import FilePaths, FileRef, Layout, PluginFormat, PluginMap


def _take(stream: io.BytesIO, size: int) -> bytes:
    """The next ``size`` bytes; ValueError where the patch ends first."""
    chunk = stream.read(size)
    if len(chunk) != size:
        raise ValueError("the patch ends before its layout does")
    return chunk


def _u32(stream: io.BytesIO, byteorder: Literal["little", "big"]) -> int:
    return int.from_bytes(_take(stream, 4), byteorder)


# -- Synplant 1 ----------------------------------------------------------------

_SYNPLANT_MAGIC = b"\x18\xcf\x88\xc3"
_SYNPLANT_TAG = b"dniW01OC"
_SYNPLANT_VERSION = 154
_SYNPLANT_PROGRAM = b"\x10\xa5\xce\x91"
_SYNPLANT_GENOME_BYTES = 245


def _synplant_text(stream: io.BytesIO) -> str:
    return _take(stream, 4 * _u32(stream, "little")).decode("utf-32-le")


def _synplant_refs(patch: bytes) -> list[FileRef] | None:
    """Every program's .synp path, in program order; None for anything but the measured layout."""
    if len(patch) < 24 or patch[:4] != _SYNPLANT_MAGIC or patch[8:16] != _SYNPLANT_TAG:
        return None
    if struct.unpack_from("<I", patch, 4)[0] != zlib.crc32(patch[8:]):
        return None
    stream = io.BytesIO(patch[16:])
    paths = []
    try:
        if _u32(stream, "little") != _SYNPLANT_VERSION:
            return None
        for _ in range(_u32(stream, "little")):
            if _take(stream, 4) != _SYNPLANT_PROGRAM:
                return None
            _take(stream, 4)
            _synplant_text(stream)
            paths.append(FileRef(_synplant_text(stream), "patch"))
            _take(stream, _SYNPLANT_GENOME_BYTES)
    except ValueError:  # the patch ends early, or a name is not UTF-32
        return None
    return paths


# -- Microtonic 2 --------------------------------------------------------------

_MICROTONIC_MAGIC = b"\xed\xdb\x81\xa3"
_MICROTONIC_PROGRAM = b"\xed\xdd\x51\xd2"
_MICROTONIC_DRUM = b"\xed\xdc\xd1\x05"
_MICROTONIC_DRUMS = 8
_MICROTONIC_PROGRAM_BYTES = 56
_MICROTONIC_DRUM_BYTES = 96
_MICROTONIC_PATTERN_BYTES = 647
_MICROTONIC_TRAILER_BYTES = 246

# shortcut: the program path's code page is unmeasured (every one seen is ASCII); latin-1 never fails a read.
_MICROTONIC_PROGRAM_ENCODING = "latin-1"


def _microtonic_refs(patch: bytes) -> list[FileRef] | None:
    """Every program's .mtpg and every drum's .mtdp path; None for anything but the measured layout."""
    if patch[:4] != _MICROTONIC_MAGIC:
        return None
    stream = io.BytesIO(patch[4:])
    refs = []
    try:
        for _ in range(_u32(stream, "big")):
            if _take(stream, 4) != _MICROTONIC_PROGRAM:
                return None
            _take(stream, _u32(stream, "big") + 6)  # the name, two flags and the tempo
            program = _take(stream, _u32(stream, "big")).decode(_MICROTONIC_PROGRAM_ENCODING)
            refs.append(FileRef(program, "program"))
            _take(stream, _MICROTONIC_PROGRAM_BYTES)
            for _ in range(_MICROTONIC_DRUMS):
                if _take(stream, 4) != _MICROTONIC_DRUM:
                    return None
                _take(stream, _u32(stream, "big") + 1)  # the name and a flag
                drum = _take(stream, 2 * _u32(stream, "big")).decode("utf-16-be")
                refs.append(FileRef(drum, "drum"))
                _take(stream, _MICROTONIC_DRUM_BYTES)
            _take(stream, _MICROTONIC_PATTERN_BYTES)
    except ValueError:  # the patch ends early, or a drum path is not UTF-16
        return None
    return refs if len(stream.read()) == _MICROTONIC_TRAILER_BYTES else None


# -- the paths, read only ------------------------------------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class SonicChargePatchPaths:
    """The patch files a Sonic Charge state says its parts came from; read only, see the module docstring."""

    refs: Callable[[bytes], list[FileRef] | None]
    suffixes: frozenset[str]
    rewrites: bool = False
    when_empty: str | None = None

    def read(self, patch: bytes) -> tuple[FileRef, ...]:
        found = self.refs(patch) or []
        return tuple({ref.path: ref for ref in found if ref.path}.values())

    def rewrite(self, patch: bytes, ref: FileRef, path: pathlib.Path) -> bytes:
        raise StateTransformError(
            "Sonic Charge patch paths only say where a patch was loaded from; the sound is saved in the set, "
            "so nothing is relinked"
        )


# -- the effects ---------------------------------------------------------------

_PERMUT8_MAGIC = b"\x1b\x6a\x59\xf3"


def _is_permut8(patch: bytes) -> bool:
    """Whether ``patch`` is the magic, a size and a zlib stream inflating to exactly that size and ending the chunk."""
    if len(patch) < 8 or patch[:4] != _PERMUT8_MAGIC:
        return False
    (size,) = struct.unpack_from("<I", patch, 4)
    stream = zlib.decompressobj()
    try:
        body = stream.decompress(patch[8:], size + 1)
    except zlib.error:
        return False
    return len(body) == size and stream.eof and not stream.unused_data


def _sonic_charge(
    name: str,
    vst2_id: int,
    vst3_id: tuple[int, int, int, int] | None = None,
    *,
    vst2_name: str | None = None,
    measured: MeasuredState = UNMEASURED,
    scope: str = "identity only",
    layouts: tuple[Layout, ...] = (),
    file_paths: FilePaths | None = None,
) -> PluginMap:
    # No Sonic Charge VST3 state has been seen, so a VST3 is mapped by identity only.
    slug = name.lower().replace(" ", "-")
    plan = slug.replace("-", "_")
    return PluginMap(
        id=f"sonic-charge.{slug}",
        name=name,
        version=None,
        scope=scope,
        vendor="Sonic Charge",
        vst2=PluginFormat(Vst2Id(vst2_id), vst2_name or name, VERBATIM, measured, plan_name=f"{plan}_vst2"),
        vst3=None
        if vst3_id is None
        else PluginFormat(Vst3Id(vst3_id), name, Unseen(name), UNMEASURED, plan_name=f"{plan}_vst3"),
        layouts=layouts,
        file_paths=file_paths,
    )


register(
    functools.partial(
        _sonic_charge,
        "Synplant",
        1316311888,
        vst2_name="SynplantVST",
        measured=STRUCTURAL_VERBATIM,
        scope="Synplant 1 VST2 state, layout version 154; patch paths read, never rewritten",
        layouts=(Layout("Synplant 1, layout 154", lambda patch: _synplant_refs(patch) is not None),),
        file_paths=SonicChargePatchPaths(_synplant_refs, frozenset({".synp"})),
    )
)
for _name, _stored, _vst2_id in (
    ("Microtonic", "MicroTonicVST", 1316310356),
    ("Microtonic Multi", "MicroTonicVSTMulti", 1316310381),
):
    register(
        functools.partial(
            _sonic_charge,
            _name,
            _vst2_id,
            vst2_name=_stored,
            measured=STRUCTURAL_VERBATIM,
            scope="Microtonic 2 VST2 state, 8 programs of 8 drums; patch paths read, never rewritten",
            layouts=(Layout("Microtonic 2, 8 programs", lambda patch: _microtonic_refs(patch) is not None),),
            file_paths=SonicChargePatchPaths(_microtonic_refs, frozenset({".mtpg", ".mtdp"})),
        )
    )
register(
    functools.partial(
        _sonic_charge,
        "Permut8",
        1316311154,
        (1448301646, 1968206448, 1701997941, 1949827072),
        measured=STRUCTURAL_VERBATIM,
        scope="VST2 chunk, a size and a zlib stream; VST3 identity only",
        layouts=(Layout("magic, size, zlib", _is_permut8),),
    )
)
register(functools.partial(_sonic_charge, "Bitspeek", 1316311921, (1448301646, 1968402786, 1769239408, 1701145344)))
register(functools.partial(_sonic_charge, "Echobode", 1316308290, (1448301646, 1967473253, 1667788642, 1868850432)))
