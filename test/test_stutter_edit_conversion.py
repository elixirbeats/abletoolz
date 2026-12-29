"""Stutter Edit 1 banks read by name and converted into Stutter Edit 2's own patch, on synthetic banks."""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

import pytest

from abletoolz.plugins.converters.izotope_stutter_edit import encode
from abletoolz.plugins.identity.ids import Vst2Id
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.izotope_stutter_edit import (
    BANK_MAGIC,
    HEADER_MAGIC,
    LANES_MAGIC,
    OUTER_MAGIC,
    SLOT_MAGIC,
    Bank,
    GestureKind,
)

# Each effect's lanes as the engine's constructors default them, which is what an empty slot holds.
DEFAULTS: tuple[tuple[tuple[float, ...], tuple[int, ...], tuple[int, ...]], ...] = (
    ((0, 0), (1, 0, 0, 1, 0, 0), (2, 2, 2, 0, 3, 2)),
    ((0, 1, 0, 0.3), (0, 0), ()),
    ((1, 0, 0, 0.5), (0, 0), ()),
    ((0, 0, 0.5, 0.85, 0, 0.5, 0.85, 0, 0.3, 0.5, 0, 0.3, 0.5, 0), (0, 1, 0, 0, 0, 0), (5, 5, 5, 5)),
    ((120, 10572, 0, 120, 10572, 0, 1, 0.5, 0, 1, 0.5, 0), (0, 1, 0, 0, 0, 0), ()),
    ((0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0), (0, 0, 0, 1, 0, 0, 0, 0, 0, 0), (1, 0)),
    ((800, 20000, 0, 12, 1, 0), (0, 0, 0), ()),
    ((600, 20000, 0, 6, 1, 0), (0, 0, 0), ()),
    ((-10, -20, 0), (1, 0), ()),
    ((1024, 20000, 0), (0, 0), ()),
    ((16, 2, 0), (0, 0), ()),
    ((-10, 0, 0), (0, 0), ()),
)
GENERATOR = (
    ((-20, 0, 0, 6000, -6000, 0), (1, 0, 0, 0), (0, 0, 0, 3, 0)),
    ((1, 1, 0), (1, 0), ()),
    ((100, 10000, 0), (0, 0), ()),
    DEFAULTS[4],
    DEFAULTS[3],
)
# 1/4, 1/8 dotted, 1/8, 1/16, 1/32, 1/64; a pitched length is (1, note, 6, 0), as saved banks store it.
LENGTHS = ((0, 0, 5, 0), (0, 0, 6, 1), (0, 0, 6, 0), (0, 0, 7, 0), (0, 0, 8, 0), (0, 0, 9, 0))

type Lanes = tuple[tuple[float, ...], tuple[int, ...], tuple[int, ...]]


def u32(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *values)


def lanes(floats: tuple[float, ...], switches: tuple[int, ...], choices: tuple[int, ...]) -> bytes:
    return (
        u32(LANES_MAGIC, len(floats))
        + struct.pack(f"<{len(floats)}f", *floats)
        + u32(len(switches))
        + bytes(switches)
        + u32(len(choices), *choices)
    )


def slot(
    index: int,
    kind: int = 0,
    name: bytes = b"",
    effects: dict[int, Lanes] | None = None,
    lengths: tuple[tuple[int, int, int, int], ...] = LENGTHS,
    start_end: tuple[int, int] = (2, 2),
) -> bytes:
    chosen = {**dict(enumerate(DEFAULTS)), **(effects or {})}
    body = u32(index, SLOT_MAGIC, 12, kind, len(name)) + name + u32(12)
    body += b"".join(lanes(*chosen[effect]) for effect in range(12))
    body += u32(len(lengths)) + b"".join(u32(*length) for length in lengths) + u32(*start_end)
    return body + u32(5) + b"".join(lanes(*lane) for lane in GENERATOR)


def chunk(slots: dict[int, bytes] | None = None, name: bytes = b"Default", settings: bytes = bytes(1030)) -> bytes:
    """A Stutter Edit 1 VST2 chunk in the measured framing, every slot empty unless given."""
    given = slots or {}
    bank = u32(BANK_MAGIC, 1030, 470, 12, HEADER_MAGIC, 60, 128)
    bank += b"".join(given.get(index, slot(index)) for index in range(128))
    rest = u32(len(bank)) + bank + u32(1030) + settings
    component = u32(OUTER_MAGIC, 12, len(rest)) + rest
    return u32(len(component)) + component + u32(len(name)) + name


def decode(data: bytes) -> ET.Element:
    """JUCE's ``ValueTree::readFromStream``, every property as its text, a bool as True/False."""
    position = 0

    def take(length: int) -> bytes:
        nonlocal position
        position += length
        return data[position - length : position]

    def compressed() -> int:
        head = take(1)[0]
        value = int.from_bytes(take(head & 0x7F), "little")
        return -value if head & 0x80 else value

    def text() -> str:
        end = data.index(b"\0", position)
        return take(end - position + 1)[:-1].decode()

    def tree() -> ET.Element:
        element = ET.Element(text())
        for _ in range(compressed()):
            name = text()
            body = take(compressed())
            kind, value = body[0], body[1:]
            if kind == 1:
                element.set(name, str(struct.unpack("<i", value)[0]))
            elif kind == 4:
                element.set(name, repr(struct.unpack("<d", value)[0]))
            elif kind == 5:
                element.set(name, value[:-1].decode())
            else:
                element.set(name, {2: "True", 3: "False"}[kind])
        for _ in range(compressed()):
            element.append(tree())
        return element

    root = tree()
    assert position == len(data)
    return root


def convert(raw: bytes) -> tuple[ET.Element, tuple[str, ...]]:
    planned = CATALOG.converter("izotope.stutter-edit-1", "izotope.stutter-edit-2")
    assert planned is not None
    converted = planned.convert(raw, None)
    return decode(converted.patch), converted.notices


def curve(gesture: ET.Element, path: str) -> dict[str, str]:
    element = gesture.find(path)
    assert element is not None, path
    return element.attrib


def gesture_at(state: ET.Element, index: int) -> ET.Element:
    return state.findall("BankState/Bank/Gesture")[index]


def test_the_engine_defaults_read_back_by_name() -> None:
    bank = Bank.parse(chunk({5: slot(5, 1, b"Kind of Dub")}))
    assert bank.name == "Default"
    assert [g.kind for g in bank.gestures].count(GestureKind.EMPTY) == 127
    gesture = bank.gestures[5]
    assert (gesture.name, gesture.kind) == ("Kind of Dub", GestureKind.EFFECT)
    assert gesture.value("MicroAmp", "MicroAmp Tail") == pytest.approx(0.3)
    assert gesture.value("Dry", "Drying") is True
    assert gesture.choice("GestureProcessor", "Step Time Start") == "1/8"
    assert gesture.choice("GestureProcessor", "Release Mode") == "On Grid"
    assert gesture.choice("Delay", "Delay Right End") == "1/8"
    assert gesture.choice("Position", "Movement Mode") == "Grid"
    assert [length.denominator for length in gesture.lengths] == [4, 8, 8, 16, 32, 64]


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        chunk()[:-3],
        chunk() + b"\0",
        chunk({3: slot(3, 3)}),
        chunk({3: slot(3, 1, start_end=(2, 6))}),
        chunk({3: slot(3, 1, effects={0: ((0, 0), (1, 0, 0, 1, 0, 0), (2, 2, 13, 0, 3, 2))})}),
        chunk(settings=bytes(1029)),
    ],
    ids=["empty", "truncated", "trailing", "kind", "length index", "choice", "block"],
)
def test_a_chunk_the_framing_does_not_account_for_is_refused(raw: bytes) -> None:
    with pytest.raises(StateTransformError, match="Not a Stutter Edit 1 bank"):
        Bank.parse(raw)


def test_stutter_edit_1_devices_are_offered_stutter_edit_2() -> None:
    source = CATALOG.find(Vst2Id(1767527237))
    assert source is not None and source.id == "izotope.stutter-edit-1"
    assert source.layouts[0].matches(chunk())
    assert not source.layouts[0].matches(b"PluginState\0")


def test_a_gesture_becomes_stutter_edit_2_curves_in_its_units() -> None:
    effects: dict[int, Lanes] = {
        0: ((3.5, -2.0), (1, 1, 1, 0, 1, 0), (5, 11, 4, 2, 5, 3)),
        3: ((1.0, 0, 0.25, 0.75, 2.0, 0.5, 0.5, 0, 0.3, 0.5, 0, 0.3, 0.5, 0), (1, 0, 0, 0, 1, 0), (1, 8, 5, 27)),
        5: ((0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0.25, 0.75, 4.0, 0.0625, 0.5, 0), (1, 1, 0, 0, 0, 0, 0, 0, 0, 0),
            (1, 2)),
        6: ((400, 9000, -1.5, 3, 4, 0), (1, 1, 0), ()),
        11: ((-6, 3, 0), (1, 0), ()),
    }  # fmt: skip
    lengths = (*LENGTHS, (1, 60, 6, 0), (0, 0, 13, 2))
    state, notices = convert(chunk({40: slot(40, 1, b"Dubby", effects, lengths, (1, 7))}))

    assert state.get("currentGestureIndex") == "40"
    assert gesture_at(state, 0).attrib == {"name": "Empty", "empty": "1"}
    gesture = gesture_at(state, 40)
    assert gesture.attrib == {"name": "Dubby", "empty": "0"}
    rates = [element.get("value") for element in gesture.findall("StutterRateValueSet/PeriodicValue")]
    assert rates == [
        "1/4|n|rhythm", "1/8|d|rhythm", "1/8|n|rhythm", "1/16|n|rhythm", "1/32|n|rhythm", "1/64|n|rhythm",
        "60|note", "1/1024|t|rhythm",
    ]  # fmt: skip
    processor = curve(gesture, "Effects/GestureProcessor")
    assert processor == {
        "stutterActive": "1",
        "stepActive": "1",
        "palindromeActive": "0",
        "gestureLength": "4",
        "releaseMode": "2",
        "grid": "5",
        "stepMode": "3",
    }
    assert curve(gesture, "Effects/GestureProcessor/StepTime") == {
        "start": "1/16|n|rhythm", "end": "1/64|n|rhythm", "alpha": "3.5", "speed": "1.0", "locked": "1",
    }  # fmt: skip
    rate = curve(gesture, "Effects/GestureProcessor/StutterRate")
    assert (rate["start"], rate["end"], rate["alpha"]) == ("1/8|d|rhythm", "1/1024|t|rhythm", "-2.0")
    assert not gesture.findall("Effects/GestureProcessor/StepTime/Point")

    delay = gesture.find("Effects/Delay")
    assert delay is not None and delay.attrib == {"active": "1", "channelsLocked": "0"}
    assert curve(delay, "Left/Time")["start"] == "1/4|d|rhythm"
    assert curve(delay, "Right/Time")["end"] == "1/1024|t|rhythm"
    assert (curve(delay, "Left/Feedback")["start"], curve(delay, "Left/Feedback")["end"]) == ("25.0", "75.0")
    assert curve(delay, "Left/Feedback")["locked"] == "1"
    assert curve(delay, "Right/DryWet")["start"] == repr(float(struct.unpack("<f", struct.pack("<f", 0.3))[0]) * 100)

    assert curve(gesture, "Effects/Position") | {} == {
        "active": "1", "gridSize": "2", "leftRightLocked": "0", "reverseLeft": "1", "movementMode": "1",
        "reverseRight": "0",
    }  # fmt: skip
    assert curve(gesture, "Effects/Position/Left")["end"] == "0.75"
    assert curve(gesture, "Effects/Position/Right")["start"] == "0.0625"
    assert curve(gesture, "Effects/Lowpass/Cutoff") == {
        "start": "400.0", "end": "9000.0", "alpha": "-1.5", "speed": "1.0", "locked": "1",
    }  # fmt: skip
    assert curve(gesture, "Effects/Lowpass/DryWet")["start"] == "1.0"
    assert curve(gesture, "Effects/DryGain")["active"] == "1"
    assert curve(gesture, "Effects/WetGain/Level")["end"] == "3.0"
    for own in ("Flanger", "Chorus", "CombFilter", "Phaser", "Tapestop", "Limiter", "Reverb", "Distortion"):
        assert curve(gesture, f"Effects/{own}")["active"] == "0"

    assert notices[0].startswith("1 gestures converted by name and range, not by ear")
    said = " ".join(notices)
    assert "1 gesture (notes 40) use the delay" in said
    assert "grid size keeps Stutter Edit 1's index" in said
    assert "two dry switches" not in said and "bandpass" not in said and "bank-wide" not in said


def test_what_has_no_counterpart_is_said() -> None:
    effects: dict[int, Lanes] = {
        4: (DEFAULTS[4][0], (1, 1, 0, 0, 0, 0), ()),
        5: ((0.5, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0), (1, 0, 0, 1, 0, 0, 0, 0, 0, 0), (0, 0)),
        8: ((-10, -20, 0), (1, 0), ()),
    }
    _, notices = convert(chunk({9: slot(9, 1, b"Hits", effects), 10: slot(10, 2, b"Noise")}, settings=b"\1" * 1030))
    said = " ".join(notices)
    assert "notes 9) use Stutter Edit 1's bandpass" in said
    assert "slider or grid-range values, which are left out" in said
    assert "dry switches set differently" in said
    assert "(notes 10) are noise generators" in said
    assert "bank-wide settings are not read" in said


def test_values_and_counts_are_written_as_juce_writes_them() -> None:
    index = encode(ET.Element("PluginState", currentGestureIndex="300"))
    assert index == b"PluginState\0\1\1currentGestureIndex\0\1\5\1" + struct.pack("<i", 300) + b"\0"
    assert encode(ET.Element("Bank", dirty="True")) == b"Bank\0\1\1dirty\0\1\1\2\0"
    assert encode(ET.Element("Point", value="1/8|n|rhythm")) == b"Point\0\1\1value\0\1\x0e\x051/8|n|rhythm\0\0"
    parent = ET.Element("Bank")
    parent.extend(ET.Element("G") for _ in range(256))
    assert encode(parent) == b"Bank\0\0\2\0\1" + b"G\0\0\0" * 256


def test_a_converted_bank_holds_the_typed_header_stutter_edit_2_saves() -> None:
    state, _ = convert(chunk())
    assert state.attrib == {"version": "2.0.0b34", "currentGestureIndex": "0"}
    assert curve(state, "AUTOMATABLE_PARAMETERS/PARAM") == {"id": "global_filter_position", "value": "0.5"}
    bank = state.find("BankState/Bank")
    assert bank is not None and bank.attrib == {
        "version": "2.0.0b34", "name": "Default", "readonly": "False", "dirty": "True"
    }  # fmt: skip
    assert len(bank) == 128
