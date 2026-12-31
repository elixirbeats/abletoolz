"""Waves' plugins.

Waves ships plugins inside shells (``WaveShell<n>-VST``) and moves them between shells across installs, so the
UniqueId names the plugin, not the shell path. Mono, Stereo and Mono/Stereo are separate plugins.

A WaveShell 10 or 11 VST2 chunk is the shell's preset record, and the VST3 saves the same record plus a bypass
element. WaveShell 16 renamed J37 and Reel ADT but kept their ids, so their VST3 is written under the new
name; its states use a different layout and aren't read.

A Waves state isn't sample-rate portable: one saved at 48 kHz and loaded at 44.1 kHz had a value rewritten.
"""

from __future__ import annotations

import dataclasses
import functools
import struct

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import Unseen
from abletoolz.plugins.state.measured import IDENTITY_ONLY, STRUCTURAL_REFRAME, STRUCTURAL_VERBATIM, UNMEASURED
from abletoolz.plugins.state.plugin_map import Layout, PluginFormat, PluginMap, refused

BYPASS = b'<Bypass Version="1.0" Bypass="0"/>\n'
"""What a WaveShell 10 or 11 VST3 writes after the preset record."""

_HEADER = struct.Struct(">I2I4s4sI4s")
_SPARE = 4  # the bytes after the XML that nothing reads


def is_preset_record(patch: bytes) -> bool:
    """Whether ``patch`` is a WaveShell 10 or 11 preset record, by its header and byte counts."""
    if len(patch) < _HEADER.size + _SPARE:
        return False
    size, three, one, _, setup, xml_size, tag = _HEADER.unpack_from(patch)
    return (
        (size, three, one, tag) == (len(patch), 3, 1, b"XPst")
        and setup in (b"setA", b"setB")
        and _HEADER.size + xml_size + _SPARE == len(patch)
    )


@dataclasses.dataclass(frozen=True, slots=True)
class BypassTrailer:
    """A WaveShell 10 or 11 VST3: the VST2 chunk, then the shell's bypass element."""

    def lift(self, state: bytes) -> bytes:
        if not state.endswith(BYPASS):
            raise StateTransformError(
                "A WaveShell 10 or 11 VST3 state ends in its bypass element, and this one does not"
            )
        return state[: -len(BYPASS)]

    def lower(self, patch: bytes) -> bytes:
        return patch + BYPASS


@dataclasses.dataclass(frozen=True, slots=True)
class ShellClientVst2:
    """A WaveShell VST2 chunk, read as it is. Writing one is refused: a shell client's VST2 record isn't written."""

    def lift(self, state: bytes) -> bytes:
        return state

    @refused
    def lower(self, patch: bytes) -> bytes:
        raise StateTransformError("Writing a WaveShell client as a VST2 device is not supported")


# Each row: the VST2's name (also the map's), its UniqueId, the VST3's name where it differs, its class id, and
# which formats the sets hold states of: "both", "vst2", "vst3" or "" for identity only.
_PLUGINS: tuple[tuple[str, int, str, tuple[int, int, int, int], str], ...] = (
    ("Smack Attack Stereo", 1414746195, "", (1448301652, 1397773171, 1835098987, 543257716), "both"),
    ("Smack Attack Mono", 1414746189, "", (1448301652, 1397771635, 1835098987, 543257716), ""),
    ("J37 Stereo", 1412642643, "Abbey Road J37 Tape Stereo", (1448301652, 859263850, 859250803, 1952805477), "both"),
    ("J37 Mono", 1412642637, "Abbey Road J37 Tape Mono", (1448301652, 859262314, 859250797, 1869508352), ""),
    ("Reel ADT Stereo", 1094997075, "", (1448301633, 1146377074, 1701145632, 1633973280), "both"),
    ("Reel ADT Mono", 1094997069, "", (1448301633, 1146375538, 1701145632, 1633973280), ""),
    ("Reel ADT Mono/Stereo", 1094997080, "", (1448301633, 1146378354, 1701145632, 1633973280), ""),
    ("Reel ADT Live Stereo", 1094995027, "", (1448301633, 1145852786, 1701145632, 1633973280), "both"),
    ("Reel ADT Live Mono", 1094995021, "", (1448301633, 1145851250, 1701145632, 1633973280), ""),
    ("Reel ADT Live Mono/Stereo", 1094995032, "", (1448301633, 1145854066, 1701145632, 1633973280), ""),
    ("Reel ADT2V Stereo", 1094988371, "", (1448301633, 1144148850, 1701145632, 1633973298), "vst2"),
    ("Reel ADT2V Mono/Stereo", 1094988376, "", (1448301633, 1144150130, 1701145632, 1633973298), ""),
    ("Reel ADT2V Live Stereo", 1095512659, "", (1448301633, 1278366578, 1701145632, 1633973298), "vst2"),
    ("Reel ADT2V Live Mono/Stereo", 1095512664, "", (1448301633, 1278367858, 1701145632, 1633973298), ""),
    ("F6 Stereo", 1363424595, "", (1448301649, 1144345446, 908096372, 1701995887), "vst2"),
    ("F6 Mono", 1363424589, "", (1448301649, 1144343910, 908094831, 1852768370), ""),
    ("F6-RTA Stereo", 1363434067, "", (1448301649, 1146770278, 908948084, 1629516660), "both"),
    ("F6-RTA Mono", 1363434061, "", (1448301649, 1146768742, 908948084, 1629515119), ""),
    ("MannyM TripleD Stereo", 1296913235, "", (1448301645, 1297306477, 1634627193, 1830843506), "both"),
    ("MannyM TripleD Mono", 1296913229, "", (1448301645, 1297304941, 1634627193, 1830843506), ""),
    ("Kramer Tape Stereo", 1413566547, "", (1448301652, 1095783275, 1918987621, 1914729569), "both"),
    ("Kramer Tape Mono", 1413566541, "", (1448301652, 1095781739, 1918987621, 1914729569), ""),
    ("PuigChild 670 Stereo", 1178814547, "", (1448301638, 1128813424, 1969842019, 1751739492), "both"),
    ("PuigChild 660 Mono", 1178814541, "", (1448301638, 1128811888, 1969842019, 1751739492), ""),
    ("Torque Stereo", 1146245715, "", (1448301636, 1381127028, 1869771125, 1696625524), "both"),
    ("Torque Mono", 1146245709, "", (1448301636, 1381125492, 1869771125, 1696623983), ""),
    ("Torque-Live Stereo", 1146243411, "", (1448301636, 1380537204, 1869771125, 1697475689), "both"),
    ("Torque-Live Mono", 1146243405, "", (1448301636, 1380535668, 1869771125, 1697475689), ""),
    ("SSLChannel Stereo", 1396918355, "", (1448301651, 1128813427, 1936483176, 1634627173), "both"),
    ("SSLChannel Mono", 1396918349, "", (1448301651, 1128811891, 1936483176, 1634627173), ""),
    ("SSLGChannel Stereo", 1396918099, "", (1448301651, 1128747891, 1936484195, 1751215726), "both"),
    ("SSLGChannel Mono", 1396918093, "", (1448301651, 1128746355, 1936484195, 1751215726), ""),
    ("SSLComp Stereo", 1397506899, "", (1448301651, 1279480691, 1936483183, 1836064883), "both"),
    ("SSLComp Mono", 1397506893, "", (1448301651, 1279479155, 1936483183, 1836064877), ""),
    ("Berzerk Distortion Stereo", 1146630483, "", (1448301636, 1479627618, 1702001253, 1919623268), "vst3"),
    ("Berzerk Distortion Mono", 1146630477, "", (1448301636, 1479626082, 1702001253, 1919623268), ""),
    ("Scheps 73 Stereo", 1312240467, "", (1448301646, 926110579, 1667786096, 1931491123), "vst3"),
    ("Scheps 73 Mono", 1312240461, "", (1448301646, 926109043, 1667786096, 1931491123), ""),
    ("OneKnob Wetter Stereo", 1330337619, "", (1448301647, 1264014191, 1852140398, 1868701815), "vst3"),
    ("OneKnob Wetter Mono", 1330337613, "", (1448301647, 1264012655, 1852140398, 1868701815), ""),
    ("OneKnob Wetter Mono/Stereo", 1330337624, "", (1448301647, 1264015471, 1852140398, 1868701815), ""),
    ("StudioRack Stereo", 1465010259, "", (1448301655, 1380471667, 1953850473, 1869767011), "vst3"),
    ("StudioRack Mono", 1465010253, "", (1448301655, 1380470131, 1953850473, 1869767011), ""),
    ("StudioRack Mono/Stereo", 1465010264, "", (1448301655, 1380472947, 1953850473, 1869767011), ""),
    ("Bass Rider Stereo", 1112755283, "", (1448301634, 1397511010, 1634956064, 1919509605), "vst3"),
    ("Bass Rider Mono", 1112755277, "", (1448301634, 1397509474, 1634956064, 1919509605), ""),
    ("Bass Rider Live Stereo", 1112757843, "", (1448301634, 1398166370, 1634956064, 1919509605), ""),
    ("Bass Rider Live Mono", 1112757837, "", (1448301634, 1398164834, 1634956064, 1919509605), ""),
    ("Element Stereo", 1246119763, "", (1448301642, 1179079525, 1818586469, 1853104243), "vst3"),
    ("H-Comp Stereo", 1129070931, "", (1448301635, 1279349608, 761491309, 1881174900), "vst3"),
    ("H-Comp Mono", 1129070925, "", (1448301635, 1279348072, 761491309, 1881173359), ""),
    ("Waves Tune Real-Time Stereo", 1280724051, "", (1448301644, 1447842679, 1635149171, 544503150), ""),
    ("Waves Tune Real-Time Mono", 1280724045, "", (1448301644, 1447841143, 1635149171, 544503150), ""),
)

_SCOPES = {
    "both": "WaveShell 10/11 VST2 chunk and VST3 state, read off saved states of both",
    "vst2": "WaveShell 10/11 VST2 chunk read off saved states; no VST3 state measured",
    "vst3": "WaveShell 10/11 VST3 state read off saved states; no VST2 chunk measured",
    "": IDENTITY_ONLY,
}


def _waves(name: str, vst2_id: int, vst3_name: str, vst3_id: tuple[int, int, int, int], seen: str) -> PluginMap:
    # WaveShell 16 put "Abbey Road" in front of every Reel ADT's name.
    vst3_name = vst3_name or (f"Abbey Road {name}" if name.startswith("Reel ADT") else name)
    plan = "waves_" + name.lower().replace("/", "_").replace(" ", "_").replace("-", "_")
    vst3_seen = seen in ("both", "vst3")
    return PluginMap(
        id="waves." + name.lower().replace("/", "-").replace(" ", "-"),
        name=name,
        version=None,
        scope=_SCOPES[seen],
        vendor="Waves",
        vst2=PluginFormat(
            Vst2Id(vst2_id),
            name,
            ShellClientVst2(),
            STRUCTURAL_VERBATIM if seen == "both" else UNMEASURED,
            plan_name=f"{plan}_vst2",
        ),
        vst3=PluginFormat(
            Vst3Id(vst3_id),
            vst3_name,
            BypassTrailer() if vst3_seen else Unseen(vst3_name),
            STRUCTURAL_REFRAME if vst3_seen else UNMEASURED,
            NO_CONTROLLER_STATE,
            plan_name=f"{plan}_vst3",
        ),
        layouts=(Layout("WaveShell 10/11 preset record", is_preset_record),),
    )


for _row in _PLUGINS:
    register(functools.partial(_waves, *_row))
