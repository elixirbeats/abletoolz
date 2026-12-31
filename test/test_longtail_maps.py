"""The long-tail vendor maps: each plugin found by its ids, each framing on made-up patches, and AD2's key maps."""

from __future__ import annotations

import pathlib
import struct
import zlib

import pytest
from test_file_paths import plugin_device, project_set

from abletoolz.formats.fxb import FxbChunkBank
from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state import xln
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import JUCE_PRIVATE_DATA_TAG, JUCE_VST3_PREFIX, vstw_wrap
from abletoolz.plugins.state.plugin_map import FileRef, FormatState, PluginMap

VST2 = PluginKind.VST
VST3 = PluginKind.VST3
JUCE = JUCE_VST3_PREFIX

# map id: VST2 UniqueId or None, VST3 class id or None
IDS: dict[str, tuple[int | None, tuple[int, int, int, int] | None]] = {
    "acqua.taupe": (1414541366, (1448301652, 1345336174, 1970733056, 0)),
    "audiothing.wires": (2003391029, (1448301687, 1766995319, 1769104755, 0)),
    "aurally-sound.prism": (None, (*JUCE, 1098083940, 1349677933)),
    "beatsurfing.cheat-code": (1130915169, (*JUCE, 1148351863, 1130915169)),
    "beatsurfing.random-metal": (1382901108, (*JUCE, 1148351863, 1382901108)),
    "cableguys.shaperbox-3": (1128746035, (*JUCE, 1130455660, 1128746035)),
    "cardinal.cardinal": (None, (1146111520, 1634952044, 1852064612, 0)),
    "cardinal.fx": (1682140742, (1146111520, 1634952044, 1181631332, 0)),
    "cardinal.synth": (1682140755, (1146111520, 1634952044, 1399735140, 0)),
    "cherry-audio.stardust-201-tape-echo": (1400128628, (*JUCE, 1130918521, 1400128628)),
    "cherry-audio.voltage-modular-fx": (1449948230, (1448301654, 1819559542, 1869378657, 1734680685)),
    "devious-machines.duck": (1146438475, (1448301636, 1430473572, 1969449728, 0)),
    "devious-machines.pitchmonster": (1346982989, (1448301648, 1230261616, 1769235304, 1836019315)),
    "eventide.blackhole": (1213156421, (1448301640, 1330398562, 1818321771, 1752132709)),
    "future-audio-workshop.sublab": (1398951010, (1448301651, 1649173107, 1969384545, 1644167168)),
    "goodhertz.vulf-compressor-3": (1447244632, (1448301654, 1127438439, 1752834166, 1970038304)),
    "ace-studio.ace-bridge-2": (None, (*JUCE, 1097032820, 1114793063)),
    "image-line.fl-studio-vsti-multi": (1179398454, None),
    "sonnox.oxford-drum-gate": (None, (1448301647, 2017740655, 2019979122, 1679844466)),
    "initial-audio.analog-pro": (1949593701, None),
    "jam-origin.midi-guitar-3": (1296511792, (*JUCE, 1247898959, 1296511792)),
    "lhi-audio.st1b": (1398026594, (1345886286, -217818159, -2081971904, -25975415)),
    "loopmasters.bass-master": (1280131661, None),
    "minimal.rift": (1380533844, (*JUCE, 1298755177, 1380533844)),
    "minimeters.minimeters": (None, (-132614279, 1055216894, -1199651626, 40635437)),
    "minimeters.vu": (None, (-1954390818, 1815368654, -1816427321, 663914974)),
    "mixed-in-key.mixed-in-key-se": (1243, None),
    "oeksound.soothe2": (1400137794, (*JUCE, 1332046675, 1400137794)),
    "output.thermal": (1414679884, (*JUCE, 1333097584, 1414679884)),
    "plogue.chipsynth-sfc": (1346589489, (1549576086, -2097396870, -1236034654, 616215360)),
    "plugin-alliance.tomo-audiolabs-lisa": (1279873857, (1448301644, 1230193012, 1869442848, 1635083369)),
    "scaler.scaler-3-audio": (1399010118, (*JUCE, 1399016819, 1399010118)),
    "sonarworks.soundid-reference": (1347638378, (1448301648, 1398041203, 1869966948, 1768169586)),
    "sugar-bytes.effectrix": (1935828326, (1448301683, 1650812517, 1717986659, 1953655160)),
    "voxengo.span-plus": (1715036978, None),
    "wavesfactory.trackspacer-2-5": (1416311349, (1448301652, 1798452596, 1918985067, 1936744803)),
    "xln.addictive-drums-2": (2017543218, (*JUCE, 2020372033, 2017543218)),
    "xln.rc-20": (2019643971, (*JUCE, 2020372033, 2019643971)),
}


def _map(map_id: str) -> PluginMap:
    found = CATALOG.by_map_id(map_id)
    assert found is not None
    return found


@pytest.mark.parametrize("map_id", IDS)
def test_each_plugin_is_found_by_the_ids_of_its_formats(map_id: str) -> None:
    vst2, vst3 = IDS[map_id]
    plugin_map = _map(map_id)
    assert (plugin_map.vst2 is None, plugin_map.vst3 is None) == (vst2 is None, vst3 is None)
    if vst2 is not None:
        assert CATALOG.find(Vst2Id(vst2)) is plugin_map
    if vst3 is not None:
        assert CATALOG.find(Vst3Id(vst3)) is plugin_map


# A JUCE copyXmlToBinary patch, made up: the magic, the length, the XML and its terminator.
_XML = b'<?xml version="1.0" encoding="UTF-8"?> <Patch gain="0.5"/>\x00'
PATCH = b"VC2!" + struct.pack("<I", len(_XML) - 1) + _XML


@pytest.mark.parametrize(
    ("map_id", "trailer"),
    [
        ("beatsurfing.cheat-code", 31),
        ("beatsurfing.low", 60),
        ("scaler.scaler-2", 60),
        ("minimeters.audio-server", 60),
        ("minimal.rift", 60),
        ("cableguys.shaperbox-3", 60),
        ("aurally-sound.prism", 60),
        ("xln.addictive-drums-2", 60),
    ],
)
def test_a_juce_vst3_state_is_the_patch_and_the_trailer(map_id: str, trailer: int) -> None:
    plugin_map = _map(map_id)
    state = plugin_map.lower(PATCH, VST3)
    assert state.controller == b"" and state.state.startswith(PATCH) and state.state.endswith(JUCE_PRIVATE_DATA_TAG)
    assert len(state.state) == len(PATCH) + trailer
    assert plugin_map.lift(state, VST3) == PATCH
    with pytest.raises(StateTransformError):
        plugin_map.lift(FormatState(PATCH, b""), VST3)


def test_an_empty_notegrabber_patch_is_the_trailer_alone() -> None:
    notegrabber = _map("navie-d.notegrabber2")
    lowered = notegrabber.lower(b"", VST3)
    assert len(lowered.state) == 60 and notegrabber.lift(lowered, VST3) == b""


@pytest.mark.parametrize(
    ("map_id", "fx_id", "version", "trailer"),
    [
        ("future-audio-workshop.sublab", 1398951010, 65536, 60),
        ("venn-audio.v-clip", 1449356400, 65539, 60),
        ("audiothing.wires", 2003391029, 66053, 60),
        ("vital.vital", 1449751649, 66821, 31),
        ("eventide.quadravox", 1366647895, 198411, 60),
        ("schulz-audio.oszillos-mega-scope", 1112493395, 69502, 60),
        ("sonarworks.soundid-reference", 1347638378, 330754, 60),
    ],
)
def test_a_vstw_vst3_state_banks_the_patch_and_trailer_under_the_vst2_id(
    map_id: str, fx_id: int, version: int, trailer: int
) -> None:
    plugin_map = _map(map_id)
    state = plugin_map.lower(PATCH, VST3)
    assert state.controller == b"" and state.state.startswith(b"VstW")
    bank = FxbChunkBank.parse(state.state[16:])
    assert (int.from_bytes(bank.fx_id, "big", signed=True), bank.fx_version) == (fx_id, version)
    assert len(bank.chunk) == len(PATCH) + trailer and bank.chunk.startswith(PATCH)
    assert plugin_map.lift(state, VST3) == PATCH


def test_soundid_reads_an_older_builds_shorter_trailer() -> None:
    # An older build's own-bypass trailer: 8 zero bytes, a zero size, the tag.
    older = vstw_wrap(PATCH + bytes(16) + JUCE_PRIVATE_DATA_TAG, 1347638378, 329984)
    assert _map("sonarworks.soundid-reference").lift(FormatState(older, b""), VST3) == PATCH


def test_sforzando_vst3_is_the_vst2_chunk_after_a_zero_and_its_length() -> None:
    sforzando = _map("plogue.sforzando")
    text = b'<?xml version="1.0" ?>\r\n<AriaSave version="1"/>'
    chunk = b"CEGP" + struct.pack("<I", len(text)) + zlib.compress(text)
    state = sforzando.cross(FormatState(chunk, None), VST2, VST3)
    assert state == FormatState(struct.pack("<II", 0, len(chunk)) + chunk, b"")
    assert sforzando.cross(state, VST3, VST2) == FormatState(chunk, None)
    with pytest.raises(StateTransformError):
        sforzando.lift(FormatState(struct.pack("<II", 1, len(chunk)) + chunk, b""), VST3)


def test_span_crosses_its_bank_and_refuses_the_vst3s_own_form() -> None:
    span = _map("voxengo.span")
    bank = bytes(16) + b"abnk" + b"\x01\x02" + zlib.compress(b"<span/>")
    assert span.cross(FormatState(bank, None), VST2, VST3) == FormatState(bank, b"")
    with pytest.raises(StateTransformError):
        span.lift(FormatState(b"aprs\x8e\x15\x00\x00" + zlib.compress(b"<span/>"), b""), VST3)


def test_st4b_saves_the_same_json_in_both_formats() -> None:
    patch = b'{"version": 20200701, "product": "com.lhiaudio.st4b", "program": {"mix": 1}}\x00'
    assert _map("lhi-audio.st4b").cross(FormatState(patch, None), VST2, VST3) == FormatState(patch, b"")


def test_a_brainworx_vst3_repeats_its_state_as_the_controller() -> None:
    written = _map("plugin-alliance.bx-bassdude").lower(b"BXCk\x00\x00\x02dEfct", VST3)
    assert written.controller == written.state == b"BXCk\x00\x00\x02dEfct"


@pytest.mark.parametrize(
    "map_id",
    [
        "acqua.taupe",
        "beatsurfing.random",
        "scaler.scaler-3",
        "cardinal.synth",
        "wavesfactory.snarebuzz",
        "cherry-audio.voltage-modular",
        "sonnox.oxford-drum-gate",
    ],
)
def test_a_vst3_nobody_saw_a_state_of_is_never_written(map_id: str) -> None:
    plugin_map = _map(map_id)
    assert not plugin_map.can_write(VST3) and not plugin_map.formats[VST3].measured.predictable
    with pytest.raises(StateTransformError):
        plugin_map.lower(PATCH, VST3)


AD2_PATCH = b"COTTAD2StateVersion\x008\x00ChSelection\x00FX12\x00keyMapCurrentSelection\x00My Kit.AD2Map\x00"


@pytest.mark.parametrize(
    ("patch", "named"),
    [
        (AD2_PATCH, ("My Kit.AD2Map",)),
        (AD2_PATCH.replace(b"My Kit.AD2Map", b"AD2 Standard.AD2Map"), ()),
        (b"COTTAD2StateVersion\x008\x00", ()),
        (AD2_PATCH.replace(b"My Kit", b"/Users/me/Maps/My Kit"), ("My Kit.AD2Map",)),
        (AD2_PATCH.replace(b"My Kit", b"C:\\Maps\\My Kit"), ("My Kit.AD2Map",)),
    ],
    ids=["user map", "factory map", "no map", "posix path", "windows path"],
)
def test_an_ad2_patch_names_its_user_key_map(patch: bytes, named: tuple[str, ...]) -> None:
    assert xln.key_maps(patch) == named


def test_a_missing_key_map_is_reported_and_found_in_a_subfolder(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "Addictive Drums 2"
    monkeypatch.setattr(xln, "KEY_MAP_FOLDER", folder)
    live_set = project_set(tmp_path / "set")
    plugin_device(live_set, "Addictive Drums 2", 2017543218, AD2_PATCH)

    (missing,) = live_set.files.check().plugin_files
    assert missing.device == "Addictive Drums 2" and not missing.rewrites
    assert missing.ref == FileRef(str(folder / "My Kit.AD2Map"), kind="key map")

    (folder / "Maps").mkdir(parents=True)
    (folder / "Maps" / "My Kit.AD2Map").write_bytes(b"")
    assert live_set.files.check().plugin_files == []
