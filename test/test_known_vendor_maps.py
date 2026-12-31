"""Maps for Waves, Soundtoys, Kilohearts, u-he, Xfer, Spectrasonics, Toontrack and Sonic Charge."""

from __future__ import annotations

import struct
import zlib

import pytest

from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state import waves
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import JUCE_PRIVATE_DATA_TAG, VSTW_MAGIC
from abletoolz.plugins.state.plugin_map import FormatState, PluginMap

VST2, VST3 = PluginKind.VST, PluginKind.VST3
VENDORS = {"Waves", "Soundtoys", "Kilohearts", "u-he", "Xfer Records", "Spectrasonics", "Toontrack", "Sonic Charge"}

# Ids written out where a module works them out rather than listing them.
IDS = {
    "u-he.diva": (1147754081, (-744662167, -693157126, 305419896, 1147754081)),
    "u-he.satin": (1969771348, (-744662167, -693157126, 305419896, 1969771348)),
    "spectrasonics.omnisphere": (1097687666, (-2065113505, -1839914462, -1761942509, 1016289816)),
    "toontrack.superior-drummer-3": (1396978529, (1448301651, 1144217971, 1970300274, 1768911392)),
}


def by_id(map_id: str) -> PluginMap:
    found = CATALOG.by_map_id(map_id)
    assert found is not None, map_id
    return found


@pytest.mark.parametrize("plugin_map", [m for m in CATALOG if m.vendor in VENDORS], ids=lambda m: m.id)
def test_every_stored_id_finds_its_map(plugin_map: PluginMap) -> None:
    for plugin_format in plugin_map.formats.values():
        assert CATALOG.find(plugin_format.id) is plugin_map


@pytest.mark.parametrize("map_id", sorted(IDS))
def test_worked_out_ids_are_the_stored_ones(map_id: str) -> None:
    vst2_id, vst3_id = IDS[map_id]
    assert CATALOG.find(Vst2Id(vst2_id)) is by_id(map_id)
    assert CATALOG.find(Vst3Id(vst3_id)) is by_id(map_id)


@pytest.mark.parametrize("map_id", ["waves.f6-stereo", "soundtoys.echoboy"])
def test_a_vst3_nobody_saw_a_state_of_does_not_cross(map_id: str) -> None:
    plugin_map = by_id(map_id)
    assert not plugin_map.formats[VST3].measured.predictable
    with pytest.raises(StateTransformError, match="not measured"):
        plugin_map.cross(FormatState(b"anything"), VST2, VST3)


def _waves_record(xml: bytes, spare: bytes = b"</Pr", setup: bytes = b"setA") -> bytes:
    """A made-up preset record in the shape a WaveShell 10 or 11 saves."""
    size = 28 + len(xml) + len(spare)
    return struct.pack(">I2I4s4sI4s", size, 3, 1, b"TSPS", setup, len(xml), b"XPst") + xml + spare


WAVES_PATCH = _waves_record(b'<PresetChunkXMLTree version="2">\n</PresetChunkXMLTree>\n')


def test_a_waves_vst3_state_is_the_vst2_record_then_the_bypass_element() -> None:
    smack = by_id("waves.smack-attack-stereo")
    state = smack.cross(FormatState(WAVES_PATCH), VST2, VST3)
    assert state == FormatState(WAVES_PATCH + b'<Bypass Version="1.0" Bypass="0"/>\n', b"")
    assert smack.lift(state, VST3) == WAVES_PATCH
    # A shell client's VST2 record isn't written, so nothing swaps back.
    assert smack.can_read(VST3) and not smack.can_write(VST2)
    with pytest.raises(StateTransformError):
        smack.cross(state, VST3, VST2)
    with pytest.raises(StateTransformError):
        smack.lift(FormatState(WAVES_PATCH + b'<Bypass Version="1" Bypass="0" />\n'), VST3)
    with pytest.raises(StateTransformError):
        smack.lift(FormatState(b"not a record"), VST2)


def test_the_waves_preset_record_is_recognised_by_its_byte_counts() -> None:
    assert waves.is_preset_record(WAVES_PATCH)
    assert waves.is_preset_record(_waves_record(b"<x/>", b"\x00\x00\x00\x00", b"setB"))
    assert not waves.is_preset_record(_waves_record(b"<x/>", b""))  # a WaveShell 16 record has no spare bytes
    assert not waves.is_preset_record(WAVES_PATCH[:-1])


def test_a_soundtoys_vst3_state_is_the_vst2_text_in_a_one_program_vstw_bank() -> None:
    patch = b"WIDGET = Tremolator;\rVERSION = 4;\rSAVED_BY_VERSION = 5.4.1;\rBUILDNUM = 1;\rPRESET =0101abc;\r"
    tremolator = by_id("soundtoys.tremolator")
    state = tremolator.cross(FormatState(patch), VST2, VST3)
    assert state.controller == b""
    vst3 = state.state
    assert vst3[:16] == VSTW_MAGIC + struct.pack(">3I", 8, 1, 0)
    magic, _, form, version, fx_id, fx_version, programs = struct.unpack_from(">4si4si4sii", vst3, 16)
    assert (magic, form, version, fx_id, fx_version, programs) == (b"CcnK", b"FBCh", 2, b"StTm", 1, 1)
    assert struct.unpack_from(">i", vst3, 16 + 156) == (len(patch),)
    assert vst3.endswith(patch) and len(vst3) == 16 + 160 + len(patch)
    assert tremolator.cross(state, VST3, VST2) == FormatState(patch)
    with pytest.raises(StateTransformError):
        tremolator.lift(FormatState(patch, b""), VST3)


def test_serum_2_fx_is_found_by_its_class_id_and_never_written() -> None:
    serum_2_fx = CATALOG.find(Vst3Id((1448297816, 1718833523, 1701999981, 540156006)))
    assert serum_2_fx is not None and serum_2_fx.name == "Serum 2 FX"
    assert not serum_2_fx.plugin_format(VST3).measured.predictable
    assert not serum_2_fx.can_write(VST3)


def test_a_kilohearts_flat_payload_crosses_behind_the_same_header() -> None:
    """The older flat form, opening with the word 6, sits behind (1, length) like the zip does."""
    flat = struct.pack("<IIII", 6, 0x400, 1, 0x33) + bytes(40)
    phase_plant = by_id("kilohearts.phase-plant")
    vst3 = phase_plant.cross(FormatState(flat), VST2, VST3)
    assert vst3 == FormatState(struct.pack("<II", 1, len(flat)) + flat, b"")
    assert phase_plant.cross(vst3, VST3, VST2).state == flat


@pytest.mark.parametrize("name", ["Diva", "Satin"])
def test_u_he_text_gains_its_byte_count_and_the_controller_repeats_it(name: str) -> None:
    text = f"#pgm=init\n/*@Meta\n*/\n\n#AM={name}\n#Vers=10000\n".encode() + b"\x00\x00"
    plugin_map = by_id(f"u-he.{name.lower()}")
    framed = struct.pack("<I", len(text)) + text
    assert plugin_map.cross(FormatState(text), VST2, VST3) == FormatState(framed, framed)
    assert plugin_map.cross(FormatState(framed, framed), VST3, VST2).state == text
    with pytest.raises(StateTransformError, match="no recorded layout"):
        plugin_map.lift(FormatState(b"#pgm=init\n#AM=Podolski\n"), VST2)


def test_omnisphere_text_takes_keyscapes_vst3_header() -> None:
    text = b'<SynthMaster  vers="2.8.7c" ></SynthMaster>\x00'
    framed = struct.pack("<4IQ", 999999999, 0, 1, 0, len(text)) + text + bytes(4)
    omnisphere = by_id("spectrasonics.omnisphere")
    assert omnisphere.cross(FormatState(text), VST2, VST3) == FormatState(framed, b"")
    assert omnisphere.cross(FormatState(framed, b""), VST3, VST2).state == text
    with pytest.raises(StateTransformError, match="Omnisphere"):
        omnisphere.lift(FormatState(framed[:-1]), VST3)


def test_superior_drummer_text_goes_in_a_vstw_bank_with_the_juce_trailer() -> None:
    text = b"PlugVersion 3.4.1\nSAMPLER {\n}\n\x00"
    superior = by_id("toontrack.superior-drummer-3")
    vst3 = superior.cross(FormatState(text), VST2, VST3)
    assert vst3.controller == b""
    assert vst3.state.startswith(VSTW_MAGIC) and vst3.state.endswith(JUCE_PRIVATE_DATA_TAG)
    assert b"CcnK" in vst3.state and b"FBCh" in vst3.state and b"SD3a" in vst3.state
    assert struct.pack(">I", 197633) in vst3.state
    assert superior.cross(vst3, VST3, VST2).state == text
    with pytest.raises(StateTransformError, match="no recorded layout"):
        superior.lift(FormatState(b"SAMPLER {\n}\n"), VST2)


def permut8_chunk(body: bytes, size: int | None = None) -> bytes:
    return b"\x1b\x6a\x59\xf3" + struct.pack("<I", len(body) if size is None else size) + zlib.compress(body)


def test_a_permut8_chunk_is_its_magic_size_and_zlib_stream() -> None:
    permut8 = by_id("sonic-charge.permut8")
    chunk = permut8_chunk(bytes(16) + b"Basic Delay")
    assert permut8.lift(FormatState(chunk), VST2) == chunk
    for wrong in (permut8_chunk(b"Basic Delay", size=99), chunk + b"\x00", b"\x00" + chunk[1:]):
        with pytest.raises(StateTransformError, match="no recorded layout"):
            permut8.lift(FormatState(wrong), VST2)


@pytest.mark.parametrize("map_id", ["sonic-charge.permut8", "sonic-charge.bitspeek", "sonic-charge.echobode"])
def test_no_sonic_charge_vst3_state_is_read_or_written(map_id: str) -> None:
    plugin_map = by_id(map_id)
    assert not plugin_map.can_write(VST3)
    with pytest.raises(StateTransformError, match="not measured"):
        plugin_map.lift(FormatState(b"anything"), VST3)
