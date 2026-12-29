"""Stutter Edit 1 banks into Stutter Edit 2, gesture by gesture under the names each plugin gives its values.

Stutter Edit 2 keeps Stutter Edit 1's model: a bank of 128 gestures, one per
MIDI note, each a gesture processor (stutter, step, release, grid) and a chain
of effects whose values are curves from a start to an end, bent by an alpha
from -20 to 20, and lockable. Stutter Edit 2 hands Stutter Edit 1's patch back
as its untouched default (hosted 2026-11-02), so this writes Stutter Edit 2's
own patch: a JUCE ValueTree ``PluginState`` holding the bank, each gesture the
tree a ``.sebank`` file holds. Every converted gesture starts from the default
gesture inside the Stutter Edit 2 binary, with each effect Stutter Edit 1 has
written over its counterpart and Stutter Edit 2's own effects (flanger, chorus,
comb, phaser, tape stop, limiter, reverb, distortion) and jitters off.

The correspondence is by name, unit and range, read off Stutter Edit 1's
engine (:mod:`abletoolz.plugins.state.izotope_stutter_edit`) and Stutter Edit
2's presets and manual:

* stutter lengths, their start, end and alpha -- the stutter rate and its value
  set (``1/16|t|rhythm``; a pitched length is ``60|note``);
* step time, gesture length, release mode, grid, step mode, palindrome --
  the gesture processor's; step time as a rhythm, the rest by index, which the
  manual's lists put in the same order for release and step mode;
* MicroAmp -- the gate (width and tail, same range and default tail);
  JumpPan -- pan width, its centre from Stutter Edit 1's pan; the delay -- the
  delay, feedback and balance from 0..1 to 0..100; bandpass, lowpass, highpass,
  lofi, crusher -- the same effects, same units; the dry level and amp envelope
  -- dry and wet gain in dB;
* position -- the movement, reversal and left/right lock, and the normalized
  start and end every saved bank moves through (its slider and grid-range
  values stay at their defaults in all of them).

What nothing measured says is a notice on the converted device: the order of
the index lists the manual does not give, how each plugin bends a curve, where
the bandpass sits, which dry switch Stutter Edit 2's dry gain follows, and the
position grid size. Generator gestures (noise hits) have no counterpart and
leave their slot empty. Hosted 2026-11-02, Stutter Edit 2 reads each of the
user's 18 banks back as converted, all 128 gestures, changing only its version
stamp; it plays nothing until MIDI triggers a gesture, so no converted gesture
has been rendered against Stutter Edit 1.
"""

from __future__ import annotations

import collections
import datetime
import functools
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from abletoolz.plugins.state.catalog import Converted, converter
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.izotope_stutter_edit import Bank, Gesture, GestureKind, StutterLength
from abletoolz.plugins.state.measured import MeasuredState, StateEvidence, StateRung

VERSION = "2.0.0b34"
SLOTS = 128
_OWN_EFFECTS = ("Flanger", "Chorus", "CombFilter", "Phaser", "Tapestop", "Limiter", "Reverb", "Distortion")
_MODIFIERS = "ndt"
_MARKS = {"": "n", "D": "d", "T": "t"}
# Position's slider and grid-range values, and their defaults, which no saved bank moves off.
_UNCARRIED_POSITION = (
    "Position Left Start", "Position Left End", "Position Left Alpha", "Position Right Start", "Position Right End",
    "Position Right Alpha", "Position Start Position Left", "Position Top Left", "Grid Range Left Alpha",
    "Position Start Position Right", "Position Top Right", "Grid Range Right Alpha",
)  # fmt: skip
_UNCARRIED_DEFAULTS = (0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
# ValueTree property types Stutter Edit 2 writes other than a string.
_INT, _TRUE, _FALSE, _DOUBLE, _STRING = 1, 2, 3, 4, 5

type Property = str | int | float | bool


@functools.cache
@functools.cache  # read once, not once per gesture
def _default_gesture() -> bytes:
    return (Path(__file__).with_name("data") / "stutter-edit-2-default-gesture.xml").read_bytes()


def _number(value: float) -> str:
    return repr(float(value))


def _flag(value: object) -> str:
    return "1" if value else "0"


def _rhythm(label: str) -> str:
    """A Stutter Edit 1 note label, ``1/8 D``, as Stutter Edit 2 writes it, ``1/8|d|rhythm``."""
    note, _, mark = label.partition(" ")
    return f"{note}|{_MARKS[mark]}|rhythm"


def _length(length: StutterLength) -> str:
    if length.pitched:
        return f"{length.note}|note"
    return f"1/{length.denominator}|{_MODIFIERS[length.modifier]}|rhythm"


def _curve(parent: ET.Element, tag: str, start: str, end: str, alpha: float = 0.0, locked: object = False) -> None:
    """Replace ``parent``'s ``tag`` with a curve from ``start`` to ``end``; Stutter Edit 1 has no breakpoints."""
    for old in parent.findall(tag):
        parent.remove(old)
    ET.SubElement(parent, tag, start=start, end=end, alpha=_number(alpha), speed="1.0", locked=_flag(locked))


def _effect(effects: ET.Element, tag: str, active: object) -> ET.Element:
    element = effects.find(tag)
    if element is None:
        raise StateTransformError(f"Stutter Edit 2's default gesture has no {tag}")
    element.set("active", _flag(active))
    return element


def convert_gesture(gesture: Gesture, notes: collections.defaultdict[str, list[int]]) -> ET.Element:
    """One Stutter Edit 1 effect gesture as a Stutter Edit 2 ``Gesture``; ``notes`` collects what to say, by slot."""
    root = ET.fromstring(_default_gesture())
    root.attrib = {"name": gesture.name, "empty": "0"}
    v = gesture.values

    rates = root.find("StutterRateValueSet")
    if rates is None:
        raise StateTransformError("Stutter Edit 2's default gesture has no stutter rate set")
    rates.clear()
    for length in gesture.lengths:
        ET.SubElement(rates, "PeriodicValue", value=_length(length))

    effects = root.find("Effects")
    if effects is None:
        raise StateTransformError("Stutter Edit 2's default gesture has no effects")
    for tag in _OWN_EFFECTS:
        _effect(effects, tag, False)

    g = v["GestureProcessor"]
    processor = _effect(effects, "GestureProcessor", True)
    processor.attrib = {
        "stutterActive": _flag(g["Stutter Active"]),
        "stepActive": _flag(g["Step Active"]),
        "palindromeActive": _flag(g["Palindrome"]),
        "gestureLength": str(g["Gesture Length"]),
        "releaseMode": str(g["Release Mode"]),
        "grid": str(g["Grid"]),
        "stepMode": str(g["Step Mode"]),
    }
    _curve(
        processor,
        "StepTime",
        _rhythm(gesture.choice("GestureProcessor", "Step Time Start")),
        _rhythm(gesture.choice("GestureProcessor", "Step Time End")),
        float(g["Step Time Alpha"]),
        g["Step Time Start/End Lock"],
    )
    _curve(
        processor,
        "StutterRate",
        _length(gesture.lengths[gesture.start_length]),
        _length(gesture.lengths[gesture.end_length]),
        float(g["Stutter Length Alpha"]),
        g["Stutter Length Start/End Lock"],
    )
    jitter = processor.find("StutterRateJitter")
    if jitter is not None:
        jitter.set("active", "0")

    def curve(parent: ET.Element, tag: str, effect: str, prefix: str, lock: str, scale: float = 1.0) -> None:
        values = v[effect]
        _curve(
            parent,
            tag,
            _number(float(values[f"{prefix} Start"]) * scale),
            _number(float(values[f"{prefix} End"]) * scale),
            float(values[f"{prefix} Alpha"]),
            values[lock],
        )

    gate = _effect(effects, "Gate", v["MicroAmp"]["Micro Amp Active"])
    gate.set("tail", _number(float(v["MicroAmp"]["MicroAmp Tail"])))
    curve(gate, "Width", "MicroAmp", "MicroAmp", "Micro Start/End Lock")

    pan = _effect(effects, "Pan", v["JumpPan"]["Jump Pan Active"])
    curve(pan, "Width", "JumpPan", "Width", "Jump Pan Start/End Lock")
    centre = _number(float(v["JumpPan"]["Pan"]))
    _curve(pan, "Centre", centre, centre, locked=True)

    d = v["Delay"]
    delay = _effect(effects, "Delay", d["Delay Active"])
    delay.set("channelsLocked", _flag(d["Lock"]))
    for side in ("Left", "Right"):
        channel = delay.find(side)
        if channel is None:
            raise StateTransformError(f"Stutter Edit 2's default delay has no {side} channel")
        channel.clear()
        _curve(
            channel,
            "Time",
            _rhythm(gesture.choice("Delay", f"Delay {side} Start")),
            _rhythm(gesture.choice("Delay", f"Delay {side} End")),
            float(d[f"{side} Time Alpha"]),
            d[f"{side} Start/End Lock"],
        )
        curve(channel, "Feedback", "Delay", f"{side} Feedback", "Feedback Start/End Lock", 100.0)
        curve(channel, "DryWet", "Delay", f"{side} Balance", "Wet/Dry Start/End Lock", 100.0)

    b = v["Bandpass"]
    bandpass = _effect(effects, "Bandpass", b["Delay Bandpass Active"])
    for side in ("Left", "Right"):
        curve(bandpass, f"{side}Cutoff", "Bandpass", f"{side} Cutoff", f"Delay Bandpass {side} Start/End Lock")
        curve(bandpass, f"{side}Resonance", "Bandpass", f"{side} Q", f"Delay Bandpass {side} Resonance Start/End Lock")

    for name in ("Lowpass", "Highpass"):
        element = _effect(effects, name, v[name][f"{name} Active"])
        curve(element, "Cutoff", name, f"{name} Cutoff", f"{name} Cutoff Start/End Lock")
        curve(element, "Resonance", name, f"{name} Q", f"{name} Resonance Start/End Lock")
        _curve(element, "DryWet", "1.0", "1.0", locked=True)

    lofi = _effect(effects, "Lofi", v["Lofi"]["Lo-Fi Active"])
    curve(lofi, "SampleRate", "Lofi", "Lofi", "Lo-Fi Start/End Lock Active")
    _curve(lofi, "DryWet", "1.0", "1.0", locked=True)
    crusher = _effect(effects, "Crusher", v["Crusher"]["Crusher Active"])
    curve(crusher, "BitDepth", "Crusher", "Crusher", "Crusher Start/End Lock")
    _curve(crusher, "DryWet", "1.0", "1.0", locked=True)

    dry = _effect(effects, "DryGain", g["Dry Active"])
    curve(dry, "Level", "Dry", "Dry", "Start/End Lock")
    wet = _effect(effects, "WetGain", v["AmpEnvelope"]["Amp Active"])
    curve(wet, "Level", "AmpEnvelope", "Amp", "Amp Start/End Lock")

    p = v["Position"]
    position = _effect(effects, "Position", p["Position Active"])
    position.set("movementMode", str(p["Movement Mode"]))
    position.set("gridSize", str(p["Grid Size"]))
    position.set("reverseLeft", _flag(p["Reverse Left"]))
    position.set("reverseRight", _flag(p["Reverse Right"]))
    position.set("leftRightLocked", _flag(p["Position Left/Right Lock"]))
    for side in ("Left", "Right"):
        _curve(
            position,
            side,
            _number(float(p[f"Normalized {side} Start Position"])),
            _number(float(p[f"Normalized {side} End Position"])),
            float(p[f"Normalized {side} Alpha Position"]),
            p[f"Normalized {side} Start/End Lock"],
        )
        jitter = position.find(f"{side}Jitter")
        if jitter is not None:
            jitter.set("active", "0")

    slot = gesture.slot
    notes["bandpass"].extend([slot] if b["Delay Bandpass Active"] else [])
    notes["delay"].extend([slot] if d["Delay Active"] else [])
    notes["pan"].extend([slot] if v["JumpPan"]["Jump Pan Active"] else [])
    if p["Position Active"]:
        notes["grid size"].append(slot)
        if tuple(float(p[name]) for name in _UNCARRIED_POSITION) != _UNCARRIED_DEFAULTS:
            notes["position sets"].append(slot)
    if g["Dry Active"] != v["Dry"]["Drying"]:
        notes["dry"].append(slot)
    return root


def convert_bank(bank: Bank) -> tuple[ET.Element, tuple[str, ...]]:
    """The whole bank as Stutter Edit 2's ``PluginState``, and what the conversion could not confirm."""
    notes: collections.defaultdict[str, list[int]] = collections.defaultdict(list)
    gestures: list[ET.Element] = []
    for gesture in bank.gestures:
        if gesture.kind is GestureKind.EFFECT:
            gestures.append(convert_gesture(gesture, notes))
            continue
        if gesture.kind is GestureKind.GENERATOR:
            notes["generator"].append(gesture.slot)
        gestures.append(ET.Element("Gesture", name="Empty", empty="1"))
    converted = [g.slot for g in bank.gestures if g.kind is GestureKind.EFFECT]
    state = ET.Element("PluginState", version=VERSION, currentGestureIndex=str(converted[0] if converted else 0))
    parameters = ET.SubElement(state, "AUTOMATABLE_PARAMETERS")
    ET.SubElement(parameters, "PARAM", id="global_filter_position", value="0.5")
    ET.SubElement(state, "Automode")
    ET.SubElement(state, "MIDIOptions")
    holder = ET.SubElement(ET.SubElement(state, "BankState"), "Bank", version=VERSION, name=bank.name)
    holder.set("readonly", "False")
    holder.set("dirty", "True")
    holder.extend(gestures)
    return state, _notices(notes, len(converted), bank)


def _notices(notes: dict[str, list[int]], converted: int, bank: Bank) -> tuple[str, ...]:
    said: list[str] = []
    if converted:
        said.append(
            f"{converted} gestures converted by name and range, not by ear: each curve's alpha is copied as a "
            "number, assuming both plugins bend a curve alike, and gesture length and grid keep Stutter Edit 1's "
            "index, assuming Stutter Edit 2 lists them in the same order. Listen before relying on them."
        )

    def slots(key: str) -> str:
        found = notes.get(key, [])
        listed = ", ".join(map(str, found[:8])) + ", ..." * (len(found) > 8)
        return f"{len(found)} gesture{'s' * (len(found) != 1)} (notes {listed})"

    if notes.get("bandpass"):
        said.append(
            f"{slots('bandpass')} use Stutter Edit 1's bandpass, which its engine calls the delay bandpass; it is "
            "written as Stutter Edit 2's bandpass, which may filter more than the delay."
        )
    if notes.get("delay"):
        said.append(
            f"{slots('delay')} use the delay: its balance is written as Stutter Edit 2's dry/wet and its lock as "
            "Stutter Edit 2's channel lock, neither measured."
        )
    if notes.get("pan"):
        said.append(f"{slots('pan')} use JumpPan: its pan is written as Stutter Edit 2's pan centre, not measured.")
    if notes.get("dry"):
        said.append(
            f"{slots('dry')} have Stutter Edit 1's two dry switches set differently; Stutter Edit 2's dry gain "
            "follows the gesture's Dry Active switch, not measured."
        )
    if notes.get("grid size"):
        said.append(
            f"{slots('grid size')} use position: its grid size keeps Stutter Edit 1's index (1/4 to 1/64), and "
            "Stutter Edit 2's 11 grid sizes are not mapped."
        )
    if notes.get("position sets"):
        said.append(f"{slots('position sets')} set position slider or grid-range values, which are left out.")
    if notes.get("generator"):
        said.append(f"{slots('generator')} are noise generators, which Stutter Edit 2 has none of; left empty.")
    if any(bank.settings):
        said.append("Stutter Edit 1's bank-wide settings are not read; Stutter Edit 2 keeps its own.")
    return tuple(said)


def _compressed(value: int) -> bytes:
    """JUCE's ``writeCompressedInt``: a byte count, its top bit the sign, then the magnitude little-endian."""
    magnitude = abs(value)
    body = magnitude.to_bytes((magnitude.bit_length() + 7) // 8, "little")
    return bytes([len(body) | (0x80 if value < 0 else 0)]) + body


def _var(value: Property) -> bytes:
    if isinstance(value, bool):
        data = bytes([_TRUE if value else _FALSE])
    elif isinstance(value, int):
        data = bytes([_INT]) + struct.pack("<i", value)
    elif isinstance(value, float):
        data = bytes([_DOUBLE]) + struct.pack("<d", value)
    else:
        data = bytes([_STRING]) + value.encode() + b"\0"
    return _compressed(len(data)) + data


# The properties Stutter Edit 2 writes as something other than a string, by element and name.
_TYPED: dict[tuple[str, str], type] = {
    ("PluginState", "currentGestureIndex"): int,
    ("PARAM", "value"): float,
    ("Bank", "readonly"): bool,
    ("Bank", "dirty"): bool,
}


def encode(element: ET.Element) -> bytes:
    """``element`` as JUCE's ``ValueTree::writeToStream`` writes it."""
    out = [element.tag.encode() + b"\0", _compressed(len(element.attrib))]
    for name, text in element.attrib.items():
        kind = _TYPED.get((element.tag, name), str)
        value: Property = text == "True" if kind is bool else kind(text)
        out += [name.encode() + b"\0", _var(value)]
    out.append(_compressed(len(element)))
    out += [encode(child) for child in element]
    return b"".join(out)


@converter(
    "izotope.stutter-edit-1",
    "izotope.stutter-edit-2",
    MeasuredState(StateRung.RE_ENCODE, (StateEvidence.HOSTED,), datetime.date(2026, 11, 2)),
)
def stutter_edit_1_to_2(patch: bytes, program: int | None) -> Converted:
    """A Stutter Edit 1 bank, all 128 gestures, as Stutter Edit 2's own patch; the program is not used."""
    state, notices = convert_bank(Bank.parse(patch))
    return Converted(encode(state), notices)
