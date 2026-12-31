"""Arturia's plugins.

Prophet V3, ARP 2600 V3, Modular V3, Piano V3 and Wurli V3 keep their patch as
a Boost text archive with a map of named numbers: the same archive twice in a
VST2 chunk, and one archive in each VST3 half, which is how Live saves them.
Hosted, each VST3 plays a patch handed to it that way as its VST2 does.
The rest of the V Collection and Arturia's effects are mapped by identity
and by what saved sets show of their state.
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import functools
import pathlib
import re

from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state.arturia_v import (
    BothHalves,
    FirstArchive,
    OneArchive,
    SecondArchive,
    arturia_au,
    holds_two_archives,
)
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import VERBATIM, Unseen
from abletoolz.plugins.state.measured import (
    STRUCTURAL_REFRAME,
    STRUCTURAL_VERBATIM,
    UNMEASURED,
    MeasuredState,
    StateEvidence,
    StateRung,
)
from abletoolz.plugins.state.plugin_map import AUDIO_SUFFIXES, FileRef, Layout, PluginFormat, PluginMap

ARTURIA_VST3 = (1098019957, 1096173907)
ARTURIA_VST3_TAIL = 1349676899


def _v3(map_id: str, name: str, unique_id: int, plan: str, version: str) -> PluginMap:
    measured = MeasuredState(StateRung.VERBATIM, (StateEvidence.HOSTED,), datetime.date(2026, 10, 31))
    split = MeasuredState(StateRung.REFRAME, (StateEvidence.HOSTED,), datetime.date(2026, 10, 31))
    return PluginMap(
        id=map_id,
        name=name,
        version="3",
        scope=f"{version}; the same archive twice, with its map of named numbers; the VST3 is written, not read",
        vendor="Arturia",
        vst2=PluginFormat(Vst2Id(unique_id), name, VERBATIM, measured, plan_name=f"{plan}_vst2"),
        vst3=PluginFormat(
            Vst3Id((*ARTURIA_VST3, unique_id, ARTURIA_VST3_TAIL)),
            name,
            FirstArchive(name),
            split,
            SecondArchive(name),
            plan_name=f"{plan}_vst3",
        ),
        layouts=(Layout("two archives", holds_two_archives),),
    )


@register
def prophet_v3() -> PluginMap:
    # The VST3 was once written as the VST2 chunk with no controller half; hosted, it ignores a patch handed that way.
    return _v3("arturia.prophet-v3", "Prophet V3", 1347571507, "prophet_v3", "3.9.1.1843")


# -- Piano V and Wurli V: the second generation, and the third that reads it -----------------
#
# Piano V2 and Wurli V2 already save what their V3 successors do: Boost text archives holding a map of named
# numbers. Piano V2's VST2 chunk is two archives behind their lengths; the first is an older copy with fewer
# names and no preset record, the second the patch. Wurli V2's VST3 writes one archive as both halves. Each V3
# keeps the same archive twice in its VST2 chunk and as its VST3 halves.


@register
def piano_v2() -> PluginMap:
    measured = MeasuredState(StateRung.VERBATIM, (StateEvidence.STRUCTURAL,))
    return PluginMap(
        id="arturia.piano-v2",
        name="Piano V2",
        version="2",
        scope="VST2; two archives behind their lengths, an older copy and the patch",
        vendor="Arturia",
        vst2=PluginFormat(Vst2Id(1349083442), "Piano V2", VERBATIM, measured, plan_name="piano_v2_vst2"),
        layouts=(Layout("two archives", holds_two_archives),),
    )


@register
def piano_v3() -> PluginMap:
    return _v3("arturia.piano-v3", "Piano V3", 1349083443, "piano_v3", "3.3.3.6106")


@register
def wurli_v2() -> PluginMap:
    measured = MeasuredState(StateRung.VERBATIM, (StateEvidence.STRUCTURAL,))
    return PluginMap(
        id="arturia.wurli-v2",
        name="Wurli V2",
        version="2",
        scope="VST3; one archive as both halves",
        vendor="Arturia",
        vst3=PluginFormat(
            Vst3Id((*ARTURIA_VST3, 1465209394, ARTURIA_VST3_TAIL)),
            "Wurli V2",
            OneArchive("Wurli V2"),
            measured,
            plan_name="wurli_v2_vst3",
        ),
        layouts=(Layout("two archives", holds_two_archives),),
    )


@register
def wurli_v3() -> PluginMap:
    return _v3("arturia.wurli-v3", "Wurli V3", 1465209395, "wurli_v3", "3.0.3.6106")


@register
def arp_2600_v3() -> PluginMap:
    return _v3("arturia.arp-2600-v3", "ARP 2600 V3", 1095913523, "arp_2600_v3", "3.13.3.6106")


@register
def modular_v3() -> PluginMap:
    return _v3("arturia.modular-v3", "Modular V3", 1297040435, "modular_v3", "3.13.3.6106")


# -- CMI V: the samples its voices play ------------------------------------------------
#
# Each voice keeps its sample in an object named ``Voice<n>_AudioSampleObject`` in the text archive: the
# name, a byte count, then that many bytes of a portable binary archive -- its signature, five bytes, and the
# path in a fixed 256 byte field, padded with NULs. Factory sounds are named relative to the plugin's own
# library ("Factory/MALLETS/BASSMAR1.wav"), or by its absolute path when it is the plugin's own resource
# (".../CMI V/resources/.../data0.bin", not a sample); a sample the user loaded is an absolute path. The
# patch holds two copies of every voice, one per section, and both name the same file. Measured 2026-10-24
# over the user's sets: all 236 voice objects in 11 states have this layout.
#
# A rewrite fills the same field, so nothing else in the patch moves. Measured 2026-10-24 in DawDreamer with
# the installed CMI V VST2: a user's bass loop patch whose sample is missing here renders silence; relinked
# to a generated 1 kHz tone, all 72 keys of a sweep sound that tone, a semitone apart, and the state CMI V
# saves back still names it.

_SAMPLE_OBJECT = re.compile(rb" \d+ Voice\d+_AudioSampleObject (\d+) ")
_SAMPLE_HEAD = b"\x01\x16serialization::archive\x01\x0a\x00\x00\x00"
_SAMPLE_PATH_BYTES = 256
_ABSOLUTE_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")


def _sample_fields(patch: bytes, objects: re.Pattern[bytes]) -> list[tuple[int, str]]:
    """Where each sample object's 256 byte path field starts, and the path it holds."""
    fields = []
    for match in objects.finditer(patch):
        start = match.end()
        blob = patch[start : start + int(match.group(1))]
        if not blob.startswith(_SAMPLE_HEAD) or len(blob) < len(_SAMPLE_HEAD) + _SAMPLE_PATH_BYTES:
            continue
        field_at = start + len(_SAMPLE_HEAD)
        raw = patch[field_at : field_at + _SAMPLE_PATH_BYTES].split(b"\x00", 1)[0]
        try:
            fields.append((field_at, raw.decode("utf-8")))
        except UnicodeDecodeError:
            continue
    return fields


@dataclasses.dataclass(frozen=True, slots=True)
class ArturiaSamplePaths:
    """The samples a patch's sample objects play, where they were loaded from on disk.

    ``objects`` finds the plugin's sample objects by name. Paths relative to
    the plugin's own library are its factory and user content, which it finds
    itself, and are not reported.
    """

    product: str
    objects: re.Pattern[bytes] = _SAMPLE_OBJECT
    rewrites: bool = True
    when_empty: str | None = None
    suffixes: frozenset[str] = AUDIO_SUFFIXES

    def read(self, patch: bytes) -> tuple[FileRef, ...]:
        names = dict.fromkeys(
            path
            for _, path in _sample_fields(patch, self.objects)
            if _ABSOLUTE_PATH.match(path) and pathlib.PurePath(path.replace("\\", "/")).suffix.lower() in self.suffixes
        )
        return tuple(FileRef(name) for name in names)

    def rewrite(self, patch: bytes, ref: FileRef, path: pathlib.Path) -> bytes:
        if not self.rewrites:
            raise StateTransformError(f"Relinking {self.product}'s samples is not measured")
        encoded = str(path).encode("utf-8")
        if len(encoded) >= _SAMPLE_PATH_BYTES:
            raise StateTransformError(f"{path} is too long for {self.product}'s {_SAMPLE_PATH_BYTES} byte path field")
        out = bytearray(patch)
        count = 0
        for field_at, stored in _sample_fields(patch, self.objects):
            if stored == ref.path:
                out[field_at : field_at + _SAMPLE_PATH_BYTES] = encoded.ljust(_SAMPLE_PATH_BYTES, b"\x00")
                count += 1
        if not count:
            raise StateTransformError(f"This {self.product} patch does not point at {ref.path}")
        return bytes(out)


# -- the rest of the V Collection and the effects: identity, and the state as far as the sets show it ---------
#
# Each saves the same text archive as the instruments above. A VST2 that always holds one archive twice reads its
# VST3 state as that patch; where the two archives sometimes differ, the formats don't swap. A format never seen
# refuses its state. An effect's VST3 is read and written as one archive in both halves; an instrument's is read only.


class _Seen(enum.StrEnum):
    """What saved sets show of a plugin's state, which is its map's scope."""

    TWICE = "VST2 holds one archive twice; the VST3 that archive as both halves"
    NOT_ALWAYS = "VST2 holds two archives, not always the same; the VST3 one archive as both halves"
    NOT_ALWAYS_EITHER = "VST2 holds two archives and the VST3 two halves, not always the same"
    VST2 = "two archives in the VST2; no VST3 state seen"
    VST3 = "one archive as both VST3 halves; no VST2 state seen"
    NONE = "identity only; no state seen"


def _v_plugin(name: str, unique_id: int, seen: _Seen, *, effect: bool = False) -> PluginMap:
    plan = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    measured = STRUCTURAL_VERBATIM if seen is _Seen.TWICE else UNMEASURED
    vst3_id = Vst3Id((*ARTURIA_VST3, unique_id, ARTURIA_VST3_TAIL))
    if seen in (_Seen.VST2, _Seen.NONE):
        vst3 = PluginFormat(vst3_id, name, Unseen(name), UNMEASURED, plan_name=f"{plan}_vst3")
    elif effect and seen in (_Seen.TWICE, _Seen.VST3):
        vst3 = PluginFormat(
            vst3_id, name, BothHalves(name), STRUCTURAL_REFRAME, SecondArchive(name), plan_name=f"{plan}_vst3"
        )
    else:
        vst3 = PluginFormat(vst3_id, name, OneArchive(name), measured, plan_name=f"{plan}_vst3")
    vst2_framing = Unseen(name) if seen in (_Seen.VST3, _Seen.NONE) else VERBATIM
    return PluginMap(
        id=f"arturia.{plan.replace('_', '-')}",
        name=name,
        version=None,
        scope=seen.value,
        vendor="Arturia",
        vst2=PluginFormat(Vst2Id(unique_id), name, vst2_framing, measured, plan_name=f"{plan}_vst2"),
        vst3=vst3,
        layouts=() if seen is _Seen.NONE else (Layout("two archives", holds_two_archives),),
    )


V_INSTRUMENTS = (
    ("Jun-6 V", 1249209905, _Seen.TWICE),
    ("Jup-8 V4", 1247105076, _Seen.TWICE),
    ("OP-Xa V", 1329748065, _Seen.TWICE),
    ("Buchla Easel V", 1114981729, _Seen.NOT_ALWAYS),
    ("DX7 V", 1148729137, _Seen.NOT_ALWAYS),
    ("Farfisa V", 1180791398, _Seen.VST2),
    ("VOX Continental V2", 1450145842, _Seen.VST2),
    ("CS-80 V4", 1129535028, _Seen.VST3),
    ("Synclavier V", 1400464236, _Seen.VST3),
    ("Synthi V", 1397642312, _Seen.VST3),
    ("Mini V4", 1296649780, _Seen.VST3),
    ("Augmented VOICES", 1096180595, _Seen.VST3),
    ("Vocoder V", 1450140527, _Seen.VST3),
    ("Acid V", 1412640819, _Seen.VST3),
    ("Augmented BRASS", 1094873715, _Seen.NONE),
    ("Augmented GRAND PIANO", 1095192686, _Seen.NONE),
    ("Augmented STRINGS", 1095988338, _Seen.NONE),
    ("Augmented WOODWINDS", 1096246391, _Seen.NONE),
    ("B-3 V2", 1416517426, _Seen.NONE),
    ("CP-70 V", 1129330480, _Seen.NONE),
    ("CZ V", 1131627386, _Seen.NONE),
    ("Clavinet V", 1131176310, _Seen.NONE),
    ("Matrix-12 V2", 1298232370, _Seen.NONE),
    ("Mellotron V", 1296847950, _Seen.NONE),
    ("MiniFreak V", 1299072598, _Seen.NONE),
    ("Prophet-VS V", 1347573331, _Seen.NONE),
    ("SEM V2", 1329746738, _Seen.NONE),
    ("SQ80 V", 1397831728, _Seen.NONE),
    ("Solina V2", 1399811122, _Seen.NONE),
    ("Stage-73 V2", 1400137522, _Seen.NONE),
)

# Chorus JUN-6 and Dist TUBE-CULTURE are mapped with their AU below.
EFFECTS = (
    ("Dist OPAMP-21", 1933659472, _Seen.TWICE),
    ("Comp FET-76", 1179924278, _Seen.TWICE),
    ("Rev PLATE-140", 1382371436, _Seen.TWICE),
    ("Rev SPRING-636", 1382369138, _Seen.TWICE),
    ("Rev INTENSITY", 1097623382, _Seen.TWICE),
    ("Tape MELLO-FI", 1415662949, _Seen.TWICE),
    ("Filter MINI", 1298744937, _Seen.NOT_ALWAYS_EITHER),
    ("Delay TAPE-201", 1415655984, _Seen.VST3),
    ("Efx MOTIONS", 1299149929, _Seen.VST3),
    ("Filter MS-20", 1181306227, _Seen.VST3),
    ("Efx FRAGMENTS", 1735549294, _Seen.VST3),
    ("Efx REFRACT", 1380340308, _Seen.VST3),
    ("EQ SITRAL-295", 1165054825, _Seen.VST3),
    ("Chorus DIMENSION-D", 1147759940, _Seen.VST3),
    ("Comp VCA-65", 1144403265, _Seen.VST3),
    ("Delay BRIGADE", 1298481778, _Seen.VST3),
    ("Delay ETERNITY", 1165256050, _Seen.VST3),
    ("Tape J-37", 1414148919, _Seen.VST3),
    ("Bus FORCE", 1114982003, _Seen.VST3),
    ("Pre V76", 1413827653, _Seen.VST3),
    ("Comp TUBE-STA", 1414747201, _Seen.VST3),
    ("Comp DIODE-609", 1131365481, _Seen.VST3),
    ("Bus EXCITER-104", 1479618612, _Seen.NONE),
    ("Bus PEAK", 1112756299, _Seen.NONE),
    ("Bus TRANSIENT", 1112819777, _Seen.NONE),
    ("Dist COLDFIRE", 1131365993, _Seen.NONE),
    ("Efx AMBIENT", 1095582281, _Seen.NONE),
    ("Filter M12", 1298220649, _Seen.NONE),
    ("Filter SEM", 1330857577, _Seen.NONE),
    ("Flanger BL-20", 1112289840, _Seen.NONE),
    ("Phaser BI-TRON", 1114199154, _Seen.NONE),
    ("Pitch SHIFTER-910", 1211707696, _Seen.NONE),
    ("Pre 1973", 1347565363, _Seen.NONE),
    ("Pre TridA", 1414676818, _Seen.NONE),
    ("Rev LX-24", 1380738424, _Seen.NONE),
    ("Rotary CLS-222", 1668051762, _Seen.NONE),
    ("Mix DRUMS", 1298757700, _Seen.NONE),
)
for _row in V_INSTRUMENTS:
    register(functools.partial(_v_plugin, *_row))
for _row in EFFECTS:
    register(functools.partial(_v_plugin, *_row, effect=True))


# -- Pigments and Emulator II V: CMI V's sample object, read only ---------------------------
#
# Every path seen is relative to the plugin's own library, which the plugin finds itself, so nothing is relinked.
# The VST3 is never written: Pigments' two halves don't always match, so which one to use is unknown.

_ANY_SAMPLE_OBJECT = re.compile(rb" \d+ \w*AudioSampleObject\d* (\d+) ")


@register
def pigments() -> PluginMap:
    return dataclasses.replace(
        _v_plugin("Pigments", 1264677937, _Seen.NOT_ALWAYS),
        scope="builds 1 to 6; two archives, not always the same; samples by path, read only",
        file_paths=ArturiaSamplePaths("Pigments", _ANY_SAMPLE_OBJECT, rewrites=False),
    )


@register
def emulator_ii_v() -> PluginMap:
    return dataclasses.replace(
        _v_plugin("Emulator II V", 1164801329, _Seen.TWICE),
        scope="builds 1.0 to 1.6; one archive twice; samples by path, read only",
        file_paths=ArturiaSamplePaths(
            "Emulator II V", _ANY_SAMPLE_OBJECT, rewrites=False, suffixes=AUDIO_SUFFIXES | {".eiiwav"}
        ),
    )


# -- Chorus JUN-6 and Dist TUBE-CULTURE: the effects above, with their AU ------------------------------
#
# Their AU keeps the same archive under Controller State. Presets written here restored in each unit on a Mac,
# and converted sets were listened to in Live there.

_ON_A_MAC = datetime.date(2026, 11, 3)


def _with_au(name: str, unique_id: int, seen: _Seen, plan: str) -> PluginMap:
    plugin_map = _v_plugin(name, unique_id, seen, effect=True)
    measured = MeasuredState(StateRung.REFRAME, (StateEvidence.STRUCTURAL,), _ON_A_MAC)
    restored = MeasuredState(StateRung.REFRAME, (StateEvidence.HOSTED, StateEvidence.EAR), _ON_A_MAC)
    return dataclasses.replace(
        plugin_map,
        scope="one archive as both VST3 halves and as the AU's Controller State",
        vst3=dataclasses.replace(plugin_map.plugin_format(PluginKind.VST3), measured=measured),
        au=arturia_au(name, "aumf", unique_id, f"{plan}_au", restored),
    )


register(functools.partial(_with_au, "Chorus JUN-6", 1128944950, _Seen.VST3, "chorus_jun_6"))
register(functools.partial(_with_au, "Dist TUBE-CULTURE", 1416971125, _Seen.TWICE, "dist_tube_culture"))


@register
def cmi_v() -> PluginMap:
    measured = MeasuredState(StateRung.VERBATIM, (StateEvidence.STRUCTURAL,))
    return PluginMap(
        id="arturia.cmi-v",
        name="CMI V",
        version="5",
        scope="text archive of objects; each voice's sample in a fixed 256 byte path field",
        vendor="Arturia",
        vst2=PluginFormat(Vst2Id(1129138550), "CMI V", VERBATIM, measured, plan_name="cmi_v_vst2"),
        # No CMI V VST3 state seen, and its VST2's two archives sometimes differ.
        vst3=PluginFormat(
            Vst3Id((*ARTURIA_VST3, 1129138550, ARTURIA_VST3_TAIL)),
            "CMI V",
            Unseen("CMI V"),
            UNMEASURED,
            plan_name="cmi_v_vst3",
        ),
        file_paths=ArturiaSamplePaths("CMI V"),
    )
