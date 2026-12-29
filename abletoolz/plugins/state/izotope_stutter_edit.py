"""iZotope Stutter Edit 1: its bank of 128 gestures, read by the names the plugin gives each value.

A Stutter Edit 1 VST2 chunk is iZotope's VST2 wrapper (a length, the state, a
preset name) around one bank: 128 slots, one per MIDI note, each an empty
slot, an effect gesture or a generator gesture. A gesture holds twelve
effects, each three lanes of values -- 32-bit floats, one-byte switches,
unsigned choices -- then the stutter lengths it steps through and five more
lanes the generator plays. The bank ends in a 1030-byte block of bank-wide
settings that is not read.

The framing was measured on the user's 18 saved banks, every one of which it
accounts for to the byte. The names, ranges and defaults are the original
engine's (``x86_iZStutterEdit.dll``, sha256 ``833550e8...``): each effect's
constructor registers every value of each lane as (index, name, range,
default), and the defaults in each bank's empty slots match every one of them,
which is also what puts the effects in this order. Choices are indexes into the
lists below, read from the same constructors.
"""

from __future__ import annotations

import dataclasses
import enum
import struct

from abletoolz.plugins.identity.ids import Vst2Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import VERBATIM
from abletoolz.plugins.state.measured import MeasuredState, StateEvidence, StateRung
from abletoolz.plugins.state.plugin_map import Layout, PluginFormat, PluginMap

OUTER_MAGIC = 0x008974C9
BANK_MAGIC = 0xD00DCFDD
HEADER_MAGIC = 0x3B643C6D
SLOT_MAGIC = 0x3A6B47D4
LANES_MAGIC = 0x235B235D
SLOTS = 128
BANK_BLOCK = 1030

STEP_TIMES = (
    "1/4", "1/8 D", "1/8", "1/8 T", "1/16 D", "1/16", "1/16 T", "1/32 D", "1/32", "1/32 T",
    "1/64 D", "1/64", "1/64 T", "1/128 D", "1/128", "1/128 T", "1/256 D", "1/256", "1/256 T",
)  # fmt: skip
GESTURE_LENGTHS = (
    "Two bars", "1 Bar + 1/2", "1 Bar", "1/2 D", "1/2", "1/4 D", "1/4", "1/4 T", "1/8 D", "1/8", "1/8 T",
    "1/16", "1/16 T",
)  # fmt: skip
RELEASE_MODES = ("On Grid", "Full Gesture", "Latch", "Instant", "Stick")
GRIDS = ("One bar", "1/2", "1/4", "1/8", "1/8 T", "1/16", "1/16 T", "1/32", "1/64")
STEP_MODES = ("Free", "Closest", "Walk", "Skip", "Stagger", "Random")
MOVEMENT_MODES = ("Slider", "Grid", "Random")
POSITION_GRID_SIZES = ("1/4", "1/8", "1/16", "1/32", "1/64")
DELAY_TIMES = (
    "1/2", "1/4 D", "1/4", "1/4 T", "1/8 D", "1/8", "1/8 T", "1/16 D", "1/16", "1/16 T", "1/32 D", "1/32",
    "1/32 T", "1/64 D", "1/64", "1/64 T", "1/128 D", "1/128", "1/128 T", "1/256 D", "1/256", "1/256 T",
    "1/512 D", "1/512", "1/512 T", "1/1024 D", "1/1024", "1/1024 T",
)  # fmt: skip


@dataclasses.dataclass(frozen=True, slots=True)
class Effect:
    """The value names of one effect's three lanes, in the order a gesture stores them."""

    name: str
    floats: tuple[str, ...]
    switches: tuple[str, ...]
    choices: tuple[str, ...] = ()
    choice_lists: tuple[tuple[str, ...], ...] = ()


def _start_end_alpha(prefix: str) -> tuple[str, str, str]:
    return (f"{prefix} Start", f"{prefix} End", f"{prefix} Alpha")


# The twelve effects of a gesture, in stored order. A name the engine does not register is
# marked where it is given: the Delay's on switch is registered outside its constructor, the
# Lowpass constructor was not decompiled (its defaults and lane sizes match the Highpass's),
# and the engine names the Position's eleventh float "Position Top Left" twice.
EFFECTS = (
    Effect(
        "GestureProcessor",
        ("Step Time Alpha", "Stutter Length Alpha"),
        ("Stutter Active", "Step Active", "Dry Active", "Palindrome", "Step Time Start/End Lock",
         "Stutter Length Start/End Lock"),
        ("Step Time Start", "Step Time End", "Gesture Length", "Release Mode", "Grid", "Step Mode"),
        (STEP_TIMES, STEP_TIMES, GESTURE_LENGTHS, RELEASE_MODES, GRIDS, STEP_MODES),
    ),
    Effect("MicroAmp", (*_start_end_alpha("MicroAmp"), "MicroAmp Tail"), ("Micro Amp Active", "Micro Start/End Lock")),
    Effect("JumpPan", (*_start_end_alpha("Width"), "Pan"), ("Jump Pan Active", "Jump Pan Start/End Lock")),
    Effect(
        "Delay",
        ("Left Time Alpha", "Right Time Alpha", *_start_end_alpha("Left Feedback"), *_start_end_alpha("Right Feedback"),
         *_start_end_alpha("Left Balance"), *_start_end_alpha("Right Balance")),
        ("Delay Active", "Lock", "Left Start/End Lock", "Right Start/End Lock", "Feedback Start/End Lock",
         "Wet/Dry Start/End Lock"),
        ("Delay Left Start", "Delay Left End", "Delay Right Start", "Delay Right End"),
        (DELAY_TIMES,) * 4,
    ),
    Effect(
        "Bandpass",
        (*_start_end_alpha("Left Cutoff"), *_start_end_alpha("Right Cutoff"), *_start_end_alpha("Left Q"),
         *_start_end_alpha("Right Q")),
        ("Delay Bandpass Active", "Delay Bandpass Lock", "Delay Bandpass Left Start/End Lock",
         "Delay Bandpass Right Start/End Lock", "Delay Bandpass Left Resonance Start/End Lock",
         "Delay Bandpass Right Resonance Start/End Lock"),
    ),
    Effect(
        "Position",
        (*_start_end_alpha("Position Left"), *_start_end_alpha("Position Right"), "Position Start Position Left",
         "Position Top Left", "Grid Range Left Alpha", "Position Start Position Right", "Position Top Right",
         "Grid Range Right Alpha", "Normalized Left Start Position", "Normalized Left End Position",
         "Normalized Left Alpha Position", "Normalized Right Start Position", "Normalized Right End Position",
         "Normalized Right Alpha Position"),
        ("Position Active", "Reverse Left", "Reverse Right", "Position Left/Right Lock", "Micro Left Start/End Lock",
         "Micro Right Start/End Lock", "Grid Left Start/End Lock", "Grid Right Start/End Lock",
         "Normalized Left Start/End Lock", "Normalized Right Start/End Lock"),
        ("Movement Mode", "Grid Size"),
        (MOVEMENT_MODES, POSITION_GRID_SIZES),
    ),
    Effect(
        "Lowpass",
        (*_start_end_alpha("Lowpass Cutoff"), *_start_end_alpha("Lowpass Q")),
        ("Lowpass Active", "Lowpass Cutoff Start/End Lock", "Lowpass Resonance Start/End Lock"),
    ),
    Effect(
        "Highpass",
        (*_start_end_alpha("Highpass Cutoff"), *_start_end_alpha("Highpass Q")),
        ("Highpass Active", "Highpass Cutoff Start/End Lock", "Highpass Resonance Start/End Lock"),
    ),
    Effect("Dry", _start_end_alpha("Dry"), ("Drying", "Start/End Lock")),
    Effect("Lofi", _start_end_alpha("Lofi"), ("Lo-Fi Active", "Lo-Fi Start/End Lock Active")),
    Effect("Crusher", _start_end_alpha("Crusher"), ("Crusher Active", "Crusher Start/End Lock")),
    Effect("AmpEnvelope", _start_end_alpha("Amp"), ("Amp Active", "Amp Start/End Lock")),
)  # fmt: skip
GENERATOR_LANES = 5


class GestureKind(enum.IntEnum):
    EMPTY = 0
    EFFECT = 1
    GENERATOR = 2


type Value = float | bool | int


@dataclasses.dataclass(frozen=True, slots=True)
class StutterLength:
    """One length a gesture stutters at: a note value (1/2 to 1/1024, plain, dotted or triplet) or a MIDI note."""

    pitched: bool
    note: int
    rhythm: int
    modifier: int

    @property
    def denominator(self) -> int:
        """The note value's denominator; stored as n for 1/2^(n-3)."""
        return 1 << (self.rhythm - 3)


@dataclasses.dataclass(frozen=True, slots=True)
class Gesture:
    """One slot of the bank; an empty or generator slot carries its kind and name only."""

    slot: int
    kind: GestureKind
    name: str
    values: dict[str, dict[str, Value]]
    lengths: tuple[StutterLength, ...]
    start_length: int
    end_length: int

    def value(self, effect: str, name: str) -> Value:
        return self.values[effect][name]

    def choice(self, effect: str, name: str) -> str:
        """A choice by the label the engine shows for it."""
        spec = next(item for item in EFFECTS if item.name == effect)
        labels = spec.choice_lists[spec.choices.index(name)]
        return labels[int(self.values[effect][name])]


@dataclasses.dataclass(frozen=True, slots=True)
class Bank:
    """A Stutter Edit 1 VST2 chunk: the preset name, the 128 gestures and the unread bank-wide block."""

    name: str
    gestures: tuple[Gesture, ...]
    settings: bytes

    @classmethod
    def parse(cls, chunk: bytes) -> Bank:
        """Read a chunk; anything the measured framing does not account for to the byte is refused."""
        try:
            return _parse(chunk)
        except (struct.error, IndexError, ValueError, UnicodeDecodeError) as error:
            raise StateTransformError(f"Not a Stutter Edit 1 bank: {error}") from None


class _Reader:
    def __init__(self, data: bytes, start: int = 0, end: int | None = None) -> None:
        self.data = data
        self.position = start
        self.end = len(data) if end is None else end

    def take(self, length: int) -> bytes:
        if not 0 <= length <= self.end - self.position:
            raise ValueError(f"truncated at byte {self.position}")
        self.position += length
        return self.data[self.position - length : self.position]

    def u32(self) -> int:
        value: int = struct.unpack("<I", self.take(4))[0]
        return value

    def expect(self, value: int) -> None:
        if (found := self.u32()) != value:
            raise ValueError(f"{found:#x} where {value:#x} belongs, at byte {self.position - 4}")

    def count(self, limit: int) -> int:
        if (value := self.u32()) > limit:
            raise ValueError(f"a count of {value} at byte {self.position - 4}")
        return value

    def lanes(self) -> tuple[tuple[float, ...], tuple[bool, ...], tuple[int, ...]]:
        self.expect(LANES_MAGIC)
        count = self.count(64)
        floats = struct.unpack(f"<{count}f", self.take(4 * count))
        switches = tuple(bool(byte) for byte in self.take(self.count(64)))
        count = self.count(64)
        choices = struct.unpack(f"<{count}I", self.take(4 * count))
        return floats, switches, choices


def _parse(chunk: bytes) -> Bank:
    outer = _Reader(chunk)
    size = outer.count(len(chunk))
    state = _Reader(chunk, 4, 4 + size)
    outer.take(size)
    name = outer.take(outer.count(4096)).decode("latin-1")
    if outer.position != outer.end:
        raise ValueError("bytes after the preset name")
    state.expect(OUTER_MAGIC)
    state.expect(12)
    if state.u32() != state.end - state.position:
        raise ValueError("the state's length does not account for it")
    bank_size = state.count(state.end - state.position - 4)
    bank = _Reader(chunk, state.position, state.position + bank_size)
    state.take(bank_size)
    if state.u32() != BANK_BLOCK:
        raise ValueError("an unmeasured bank-wide block size")
    settings = state.take(BANK_BLOCK)
    if state.position != state.end:
        raise ValueError("bytes after the bank-wide block")
    bank.expect(BANK_MAGIC)
    if (bank.u32(), bank.u32()) != (1030, 470):
        raise ValueError("unmeasured bank header words")
    bank.expect(12)
    bank.expect(HEADER_MAGIC)
    bank.u32()
    bank.expect(SLOTS)
    gestures = tuple(_gesture(bank, slot) for slot in range(SLOTS))
    if bank.position != bank.end:
        raise ValueError("bytes after the last gesture")
    return Bank(name.rstrip("\0"), gestures, settings)


def _gesture(bank: _Reader, slot: int) -> Gesture:
    bank.expect(slot)
    bank.expect(SLOT_MAGIC)
    bank.expect(12)
    kind = GestureKind(bank.u32())
    name = bank.take(bank.count(4096)).decode("latin-1").rstrip("\0")
    bank.expect(len(EFFECTS))
    values: dict[str, dict[str, Value]] = {}
    for effect in EFFECTS:
        floats, switches, choices = bank.lanes()
        if (len(floats), len(switches), len(choices)) != (
            len(effect.floats),
            len(effect.switches),
            len(effect.choices),
        ):
            raise ValueError(f"slot {slot}'s {effect.name} lanes are not the measured sizes")
        for names, lane in ((effect.choices, choices), (effect.floats, floats), (effect.switches, switches)):
            values.setdefault(effect.name, {}).update(zip(names, lane, strict=True))
        for choice, labels in zip(effect.choices, effect.choice_lists, strict=True):
            if not 0 <= int(values[effect.name][choice]) < len(labels):
                raise ValueError(f"slot {slot}'s {choice} is outside its {len(labels)} choices")
    lengths = tuple(_length(bank.u32(), bank.u32(), bank.u32(), bank.u32()) for _ in range(bank.count(512)))
    start, end = bank.u32(), bank.u32()
    if kind is GestureKind.EFFECT and not (start < len(lengths) and end < len(lengths)):
        raise ValueError(f"slot {slot}'s stutter lengths do not hold its start and end")
    bank.expect(GENERATOR_LANES)
    for _ in range(GENERATOR_LANES):
        bank.lanes()
    return Gesture(slot, kind, name, values, lengths, start, end)


def _length(kind: int, note: int, rhythm: int, modifier: int) -> StutterLength:
    if kind not in (0, 1) or not 0 <= note <= 127 or modifier not in (0, 1, 2) or not 4 <= rhythm <= 13:
        raise ValueError(f"an unmeasured stutter length {(kind, note, rhythm, modifier)}")
    return StutterLength(kind == 1, note, rhythm, modifier)


def _is_bank(chunk: bytes) -> bool:
    try:
        Bank.parse(chunk)
    except StateTransformError:
        return False
    return True


@register
def stutter_edit_1() -> PluginMap:
    return PluginMap(
        id="izotope.stutter-edit-1",
        name="iZotope Stutter Edit",
        version="1",
        scope="VST2 bank of 128 gestures; the bank-wide block is not read",
        vendor="iZotope",
        vst2=PluginFormat(
            Vst2Id(1767527237),
            "iZotope Stutter Edit",
            VERBATIM,
            MeasuredState(StateRung.VERBATIM, (StateEvidence.STRUCTURAL,)),
            plan_name="stutter_edit_1_vst2",
        ),
        layouts=(Layout("128-gesture bank", _is_bank),),
    )
