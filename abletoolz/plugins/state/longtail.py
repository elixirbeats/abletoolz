"""The long tail: small vendors' plugins, each one row of the same few shapes.

Most are JUCE builds. The VST2 chunk is the plugin's own patch, and the VST3 holds the same patch
plus JUCE's trailer (:class:`JuceTrailer`), or that inside a ``VstW`` bank when the VST3 was built to
replace the VST2 (:class:`JuceVstw`). A format no saved set holds a state of is identity only: a plan
can name it, and nothing is written to it.
"""

from __future__ import annotations

from functools import partial

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE, ControllerState, SameAsProcessor
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.framings import JUCE_VST3_PREFIX, VERBATIM, JuceTrailer, JuceVstw, WordThenLength
from abletoolz.plugins.state.measured import (
    IDENTITY_ONLY,
    STRUCTURAL_REFRAME,
    STRUCTURAL_VERBATIM,
    UNMEASURED,
    MeasuredState,
)
from abletoolz.plugins.state.plugin_map import Framing, Layout, PluginFormat, PluginMap

type ClassId = tuple[int, int, int, int]


def _plugin(
    map_id: str,
    name: str,
    vendor: str,
    scope: str,
    vst2: int | None,
    vst3: ClassId | None,
    framing: Framing | None = None,
    *,
    vst2_measured: MeasuredState = UNMEASURED,
    vst3_measured: MeasuredState = STRUCTURAL_REFRAME,
    controller: ControllerState | None = NO_CONTROLLER_STATE,
    vst2_name: str | None = None,
    vst3_name: str | None = None,
    plan: str | None = None,
    version: str | None = None,
    layouts: tuple[Layout, ...] = (),
) -> PluginMap:
    """One plugin's map. ``framing`` is how its VST3 holds the patch; None leaves the VST3 identity only.

    The plan names default to the map id's last part with underscores, then the format.
    """
    plan = plan or map_id.split(".")[1].replace("-", "_")
    if framing is None:
        framing, vst3_measured, controller = VERBATIM, UNMEASURED, None
    return PluginMap(
        id=map_id,
        name=name,
        version=version,
        scope=scope,
        vendor=vendor,
        vst2=None
        if vst2 is None
        else PluginFormat(Vst2Id(vst2), vst2_name or name, VERBATIM, vst2_measured, plan_name=f"{plan}_vst2"),
        vst3=None
        if vst3 is None
        else PluginFormat(
            Vst3Id(vst3), vst3_name or name, framing, vst3_measured, controller, plan_name=f"{plan}_vst3"
        ),
        layouts=layouts,
    )


_TRAILER = JuceTrailer(own_bypass=False)

_IDENTITY = "identity only"
_NO_VST3_SEEN = "identity only; no set holds its VST3"
_VST3_ONLY = "VST3 only; the patch with JUCE's trailer, read off saved sets"
_VST3_SEEN = "VST3 states read off the sets; VST2 identity only"
_BOTH_SEEN = "VST2 and VST3 measured over saved sets"
_CHUNK_AND_TRAILER = "VST2 chunk and VST3 state with JUCE's trailer, read off saved sets"
_XML_VSTW = "JUCE XML patch; the VST3 wraps it in JUCE's trailer and a VstW bank"
_JSON_VSTW = "JSON patch; the VST3 wraps it in JUCE's trailer and a VstW bank"
_CHERRY = "binary savedState patch; the VST3 adds JUCE's trailer"
_BRAINWORX = "VST3 states only in saved sets; the controller half repeats the processor half"

# Acustica Audio's Acqua plugins: their VST2 and VST3 states are built differently and nobody knows how
# they relate, so they never swap formats.
_ACQUA: tuple[tuple[str, int, ClassId], ...] = (
    ("FIRETHEPUMP", 1179136054, (1448301638, 1211118446, 1970733056, 0)),
    ("FIRETHEPUMPZL", 1179136310, (1448301638, 1211183982, 1970733056, 0)),
    ("TAUPE", 1414541366, (1448301652, 1345336174, 1970733056, 0)),
    ("TAUPECOMP", 1415786550, (1448301652, 1664103278, 1970733056, 0)),
    ("TAUPECOMPZL", 1415786806, (1448301652, 1664168814, 1970733056, 0)),
    ("TAUPEEQ", 1415917622, (1448301652, 1697657710, 1970733056, 0)),
    ("TAUPEEQZL", 1415917878, (1448301652, 1697723246, 1970733056, 0)),
    ("TAUPETAPE", 1416638518, (1448301652, 1882207086, 1970733056, 0)),
    ("TAUPETAPEZL", 1416638774, (1448301652, 1882272622, 1970733056, 0)),
    ("TAUPEZL", 1414541622, (1448301652, 1345401710, 1970733056, 0)),
)
_ACQUA_SCOPE = "identity only; the VST2 and VST3 states are not known to relate"

# MiniMeters' sub-plugins no saved set holds a state of: name suffix, VST3 class id.
_MINIMETERS: tuple[tuple[str, ClassId], ...] = (
    ("Loudness", (-578975485, -1508487014, -1274034517, -70310993)),
    ("Oscilloscope", (1059897496, 1871862946, -1867365006, 684563465)),
    ("Spectrogram", (1048272128, 2068796688, -1876113148, -679854990)),
    ("Spectrum", (-1245604697, 325605120, -2053325552, 1542455226)),
    ("Stereometer", (-624976842, -794535823, -1183882295, 615401497)),
    ("VU", (-1954390818, 1815368654, -1816427321, 663914974)),
    ("Waveform", (734487732, 1959025967, -1743356978, -2041012342)),
)

# Voxengo SPAN: both formats were seen to save this zlib bank. Its VST3 also saves Voxengo's own
# ``aprs`` form, which is refused, since nobody knows what a VST2 makes of it.
_SPAN_BANK = bytes(16) + b"abnk"

# One row per plugin: map id, name, vendor, scope, VST2 UniqueId, VST3 class id, VST3 framing.
# fmt: off
_PLUGINS = (
    *(
        partial(_plugin, f"acqua.{name.lower()}", name, "Acqua", _ACQUA_SCOPE, vst2, vst3, plan=f"acqua_{name.lower()}")
        for name, vst2, vst3 in _ACQUA
    ),
    partial(_plugin, "audiothing.wires", "Wires", "AudioThing", "VST3 VstW bank read off saved sets; no VST2 save seen",
            2003391029, (1448301687, 1766995319, 1769104755, 0), JuceVstw(2003391029, 66053),
            vst3_measured=UNMEASURED, version="1"),
    partial(_plugin, "aurally-sound.prism", "Prism", "Aurally Sound", _VST3_ONLY,
            None, (*JUCE_VST3_PREFIX, 1098083940, 1349677933), _TRAILER),
    partial(_plugin, "beatsurfing.7deadlysnares", "7DeadlySnares", "BEATSURFING", _IDENTITY,
            927224654, (*JUCE_VST3_PREFIX, 1148351863, 927224654)),
    partial(_plugin, "beatsurfing.cheat-code", "CHEat code", "BEATSURFING", _VST3_SEEN,
            1130915169, (*JUCE_VST3_PREFIX, 1148351863, 1130915169), JuceTrailer(own_bypass=True)),
    partial(_plugin, "beatsurfing.low", "LOW", "BEATSURFING", _VST3_SEEN,
            1114402679, (*JUCE_VST3_PREFIX, 1148351863, 1114402679), _TRAILER),
    partial(_plugin, "beatsurfing.random", "RANDOM", "BEATSURFING", _IDENTITY,
            1349021810, (*JUCE_VST3_PREFIX, 1148351863, 1349021810)),
    partial(_plugin, "beatsurfing.random-metal", "RANDOM Metal", "BEATSURFING", _IDENTITY,
            1382901108, (*JUCE_VST3_PREFIX, 1148351863, 1382901108)),
    partial(_plugin, "cableguys.shaperbox-3", "ShaperBox 3", "Cableguys", _CHUNK_AND_TRAILER,
            1128746035, (*JUCE_VST3_PREFIX, 1130455660, 1128746035), _TRAILER,
            vst2_measured=STRUCTURAL_VERBATIM, version="3"),
    partial(_plugin, "cardinal.cardinal", "Cardinal", "DISTRHO", _IDENTITY,
            None, (1146111520, 1634952044, 1852064612, 0)),
    partial(_plugin, "cardinal.fx", "Cardinal FX", "DISTRHO", _IDENTITY,
            1682140742, (1146111520, 1634952044, 1181631332, 0), vst2_name="CardinalFX", plan="cardinal_fx"),
    partial(_plugin, "cardinal.synth", "Cardinal Synth", "DISTRHO", "VST2 states read off the sets; VST3 identity only",
            1682140755, (1146111520, 1634952044, 1399735140, 0),
            vst2_measured=STRUCTURAL_VERBATIM, vst2_name="CardinalSynth", plan="cardinal_synth"),
    partial(_plugin, "cherry-audio.stardust-201-tape-echo", "Stardust 201 Tape Echo", "Cherry Audio", _CHERRY,
            1400128628, (*JUCE_VST3_PREFIX, 1130918521, 1400128628), _TRAILER),
    partial(_plugin, "cherry-audio.surrealistic-mg-1-plus", "Surrealistic MG-1 Plus", "Cherry Audio", _CHERRY,
            1128353095, (*JUCE_VST3_PREFIX, 1130918521, 1128353095), _TRAILER, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "cherry-audio.voltage-modular", "Voltage Modular", "Cherry Audio", _NO_VST3_SEEN,
            1449948263, (1448301654, 1819567990, 1869378657, 1734680685)),
    partial(_plugin, "cherry-audio.voltage-modular-fx", "Voltage Modular FX", "Cherry Audio", _NO_VST3_SEEN,
            1449948230, (1448301654, 1819559542, 1869378657, 1734680685)),
    partial(_plugin, "devious-machines.duck", "Duck", "Devious Machines", _XML_VSTW,
            1146438475, (1448301636, 1430473572, 1969449728, 0), JuceVstw(1146438475, 66316),
            vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "devious-machines.infiltrator", "Infiltrator", "Devious Machines", _XML_VSTW,
            1179992907, (1448301638, 1430473577, 1852205420, 1953653108), JuceVstw(1179992907, 132373),
            vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "devious-machines.pitchmonster", "PitchMonster", "Devious Machines", _XML_VSTW,
            1346982989, (1448301648, 1230261616, 1769235304, 1836019315), JuceVstw(1346982989, 66318),
            vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "eventide.blackhole", "Blackhole", "Eventide", _JSON_VSTW,
            1213156421, (1448301640, 1330398562, 1818321771, 1752132709), JuceVstw(1213156421, 198673)),
    partial(_plugin, "eventide.quadravox", "Quadravox", "Eventide", _JSON_VSTW,
            1366647895, (1448301649, 1969510257, 1969316978, 1635151736), JuceVstw(1366647895, 198411),
            vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "future-audio-workshop.sublab", "SubLab", "Future Audio Workshop",
            "Build 1.0.0; VST2 chunk and VST3 VstW bank, read off saved sets",
            1398951010, (1448301651, 1649173107, 1969384545, 1644167168), JuceVstw(1398951010, 65536),
            vst2_measured=STRUCTURAL_VERBATIM, version="1"),
    partial(_plugin, "futurephonic.rhythmizer-fusion", "Rhythmizer Fusion", "Futurephonic", _VST3_ONLY,
            None, (*JUCE_VST3_PREFIX, 1182102640, 1382577254), _TRAILER),
    partial(_plugin, "fx23.psyscope-pro", "PsyScope_Pro", "FX23", _VST3_ONLY,
            None, (*JUCE_VST3_PREFIX, 1298230901, 1399618155), _TRAILER),
    partial(_plugin, "goodhertz.vulf-compressor-3", "Ghz Vulf Compressor 3", "Goodhertz", _XML_VSTW,
            1447244632, (1448301654, 1127438439, 1752834166, 1970038304), JuceVstw(1447244632, 198406),
            vst2_measured=STRUCTURAL_VERBATIM),
    # Installed plugins no saved set holds a state of, mapped so a plan can name them.
    partial(_plugin, "ace-studio.ace-bridge-2", "ACE Bridge 2", "ACE Studio", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1097032820, 1114793063), version="2"),
    partial(_plugin, "ace-studio.ace-bridge-ara", "ACE Bridge ARA", "ACE Studio", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1097032820, 1098006834)),
    partial(_plugin, "analog-obsession.midboss", "MidBoss", "AnalogObsession", IDENTITY_ONLY,
            None, (-223418611, 14569294, 1097756514, 1296192305)),
    partial(_plugin, "dexed.dexed", "Dexed", "Digital Suburban", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1145525058, 1147500644)),
    partial(_plugin, "image-line.fl-studio-vsti", "FL Studio VSTi", "Image-Line", IDENTITY_ONLY, 1179398193, None),
    partial(_plugin, "image-line.fl-studio-vsti-multi", "FL Studio VSTi (Multi)", "Image-Line", IDENTITY_ONLY,
            1179398454, None),
    partial(_plugin, "micromusic.replicate", "Replicate", "MicroMusic", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1298230901, 1177641574)),
    partial(_plugin, "neural-note.neural-note", "NeuralNote", "Dr. Audio", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1148338549, 1314016852)),
    partial(_plugin, "potenza-dsp.amigo", "Amigo", "PotenzaDSP", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1347702362, 1097688943)),
    partial(_plugin, "sonnox.oxford-drum-gate", "Oxford Drum Gate", "Sonnox", IDENTITY_ONLY,
            None, (1448301647, 2017740655, 2019979122, 1679844466)),
    partial(_plugin, "stochas.stochas", "Stochas", "Audio Vitamins", IDENTITY_ONLY,
            None, (*JUCE_VST3_PREFIX, 1886547818, 1400139619)),
    partial(_plugin, "initial-audio.analog-pro", "Initial Analog Pro", "Initial Audio",
            "VST2 only; the chunk is JUCE's VC2! XML patch",
            1949593701, None, vst2_measured=STRUCTURAL_VERBATIM, plan="initial_analog_pro"),
    # MIDI Guitar 3's VST3 state is a zstd stream plus JUCE's trailer.
    partial(_plugin, "jam-origin.midi-guitar-3", "MIDI Guitar 3", "Jam Origin",
            "VST3 state with JUCE's trailer read off saved sets; no VST2 save seen",
            1296511792, (*JUCE_VST3_PREFIX, 1247898959, 1296511792), _TRAILER, vst3_measured=UNMEASURED, version="3"),
    partial(_plugin, "lhi-audio.st1b", "ST1b", "LHI Audio", _IDENTITY,
            1398026594, (1345886286, -217818159, -2081971904, -25975415), vst2_name="st1b"),
    partial(_plugin, "lhi-audio.st4b", "ST4b", "LHI Audio", "VST2 and VST3 save the same JSON",
            1398027362, (2083321406, 1251367701, -1398161579, 263897814), VERBATIM,
            vst2_measured=STRUCTURAL_VERBATIM, vst3_measured=STRUCTURAL_VERBATIM, vst2_name="st4b"),
    partial(_plugin, "loopmasters.bass-master", "Bass Master", "Loopmasters",
            "VST2 only; the chunk is the plugin's JSON patch", 1280131661, None, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "minimal.rift", "Rift", "Minimal Audio", _CHUNK_AND_TRAILER,
            1380533844, (*JUCE_VST3_PREFIX, 1298755177, 1380533844), _TRAILER, vst2_measured=STRUCTURAL_VERBATIM),
    # MiniMeters saves plain text, and its Audio-Server an empty JUCE patch.
    partial(_plugin, "minimeters.minimeters", "MiniMeters", "Direct", "VST3 only, read off saved states",
            None, (-132614279, 1055216894, -1199651626, 40635437), VERBATIM, vst3_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "minimeters.audio-server", "MiniMeters - Audio-Server", "Direct",
            "VST3 only, read off saved states",
            None, (*JUCE_VST3_PREFIX, 1248617586, 1835889526), _TRAILER, plan="minimeters_audio_server"),
    *(
        partial(_plugin, f"minimeters.{suffix.lower()}", f"MiniMeters - {suffix}", "Direct", _IDENTITY,
                None, vst3, plan=f"minimeters_{suffix.lower()}")
        for suffix, vst3 in _MINIMETERS
    ),
    # Mixed In Key SE's chunk isn't decoded; the map stops it being reported as unmapped.
    partial(_plugin, "mixed-in-key.mixed-in-key-se", "Mixed In Key SE", "Mixed In Key",
            "VST2 only; one opaque chunk in every saved device", 1243, None, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "navie-d.notegrabber2", "noteGRABBER2", "Navie D", _VST3_ONLY,
            None, (*JUCE_VST3_PREFIX, 1315010116, 1852798023), _TRAILER),
    partial(_plugin, "oeksound.soothe2", "soothe2", "oeksound", _BOTH_SEEN,
            1400137794, (*JUCE_VST3_PREFIX, 1332046675, 1400137794), _TRAILER,
            vst2_measured=STRUCTURAL_VERBATIM, vst2_name="soothe2_x64"),
    partial(_plugin, "oeksound.spiff", "spiff", "oeksound", _BOTH_SEEN,
            1399875137, (*JUCE_VST3_PREFIX, 1332046675, 1399875137), _TRAILER, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "output.portal", "Portal", "Output", _BOTH_SEEN,
            1347572812, (*JUCE_VST3_PREFIX, 1333097584, 1347572812), _TRAILER, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "output.thermal", "Thermal", "Output", _BOTH_SEEN,
            1414679884, (*JUCE_VST3_PREFIX, 1333097584, 1414679884), _TRAILER, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "plogue.sforzando", "sforzando", "Plogue Art et Technologie, Inc",
            "VST2 CEGP chunk; VST3 the same after a zero and its length",
            1347176273, (1549576086, -2097396870, -1236034654, 79344457), WordThenLength(0),
            vst2_measured=STRUCTURAL_VERBATIM, vst2_name="sforzando VST_x64"),
    partial(_plugin, "plogue.chipsynth-sfc", "chipsynth SFC", "Plogue Art et Technologie, Inc", _IDENTITY,
            1346589489, (1549576086, -2097396870, -1236034654, 616215360)),
    # Plugin Alliance's Brainworx plugins: saved sets hold them only as VST3, so nothing swaps formats.
    *(
        partial(_plugin, f"plugin-alliance.{slug}", name, "Plugin Alliance", _BRAINWORX, vst2, vst3, VERBATIM,
                vst3_measured=UNMEASURED, controller=SameAsProcessor(VERBATIM.lower))
        for slug, name, vst2, vst3 in (
            ("shadow-hills-mastering-compressor", "Shadow Hills Mastering Compressor", 1397247299,
             (1448301651, 1213023091, 1751213167, 1998612585)),
            ("tomo-audiolabs-lisa", "TOMO Audiolabs LISA", 1279873857,
             (1448301644, 1230193012, 1869442848, 1635083369)),
            ("vertigo-vsm-3", "Vertigo VSM-3", 1448299827, (1448301654, 1397568374, 1701999721, 1735336054)),
            ("bx-bassdude", "bx_bassdude", 1652056676, (1448301666, 2019714146, 2019517025, 1936942197)),
        )
    ),
    partial(_plugin, "polygain.polygain", "PolyGain", "PolyGain", _VST3_ONLY,
            None, (*JUCE_VST3_PREFIX, 1349479545, 1348955697), _TRAILER),
    partial(_plugin, "scaler.scaler-2", "Scaler 2", "Plugin Boutique", _VST3_SEEN,
            1399024690, (*JUCE_VST3_PREFIX, 1699570025, 1399024690), _TRAILER, vst2_name="Scaler2"),
    partial(_plugin, "scaler.scaler-audio-2", "ScalerAudio 2", "Plugin Boutique", _VST3_SEEN,
            1399009906, (*JUCE_VST3_PREFIX, 1699570025, 1399009906), _TRAILER, vst2_name="ScalerAudio2"),
    partial(_plugin, "scaler.scaler-3", "Scaler 3", "Scaler Music", _IDENTITY,
            1399024691, (*JUCE_VST3_PREFIX, 1399016819, 1399024691)),
    partial(_plugin, "scaler.scaler-3-audio", "Scaler 3 Audio", "Scaler Music", _IDENTITY,
            1399010118, (*JUCE_VST3_PREFIX, 1399016819, 1399010118)),
    partial(_plugin, "schulz-audio.oszillos-mega-scope", "Oszillos Mega Scope", "schulz.audio",
            "Build 1.13.638's VstW bank; VST2 chunk as saved",
            1112493395, (1448301634, 1330467695, 1937402220, 1819243296), JuceVstw(1112493395, 69502),
            vst2_measured=STRUCTURAL_VERBATIM, vst2_name="OszillosMegaScope", version="1"),
    # Older SoundID builds wrote a shorter trailer; both are read, and the current one is written.
    partial(_plugin, "sonarworks.soundid-reference", "SoundID Reference", "Sonarworks",
            "VST2 chunk as saved; VST3 written as build 5.12.2's VstW bank",
            1347638378, (1448301648, 1398041203, 1869966948, 1768169586), JuceVstw(1347638378, 330754),
            vst2_measured=STRUCTURAL_VERBATIM, vst2_name="SoundID Reference VST Plugin",
            vst3_name="SoundID Reference Plugin", version="5"),
    # Effectrix: one header field differs between its formats and nobody has checked whether either
    # loads the other's, so it doesn't swap.
    partial(_plugin, "sugar-bytes.effectrix", "Effectrix", "Sugar Bytes",
            "VST2 and VST3 save one binary layout; one header count differs by format",
            1935828326, (1448301683, 1650812517, 1717986659, 1953655160), VERBATIM, vst3_measured=UNMEASURED),
    partial(_plugin, "venn-audio.v-clip", "V-Clip", "Venn Audio",
            "Build 1.0.3; VST2 chunk and VST3 VstW bank, read off saved sets",
            1449356400, (1448301654, 1668051062, 761490537, 1879048192), JuceVstw(1449356400, 65539),
            vst2_measured=STRUCTURAL_VERBATIM, version="1"),
    partial(_plugin, "vital.vital", "Vital", "Vital Audio",
            "Builds 1.0.3 and 1.5.5; VST2 JSON and VST3 VstW bank, read off saved sets",
            1449751649, (1448301654, 1769234806, 1769234796, 0), JuceVstw(1449751649, 66821, own_bypass=True),
            vst2_measured=STRUCTURAL_VERBATIM, version="1"),
    partial(_plugin, "voxengo.span", "SPAN", "Voxengo",
            "the abnk bank, saved by both formats; the VST3's own aprs form is not crossed",
            880176950, (1481563200, -746173791, -1626549445, -1760074319), VERBATIM,
            vst2_measured=STRUCTURAL_VERBATIM, vst3_measured=STRUCTURAL_VERBATIM,
            layouts=(Layout("abnk bank", lambda patch: patch.startswith(_SPAN_BANK)),)),
    partial(_plugin, "voxengo.span-plus", "SPAN Plus", "Voxengo", "VST2 only",
            1715036978, None, vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "voxengo.msed", "MSED", "Voxengo", _VST3_SEEN,
            892745576, (1409289679, 649021626, -1863297394, 799268694), VERBATIM, vst3_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "wavesfactory.cassette", "Cassette", "Wavesfactory", _XML_VSTW,
            1131697253, (1448301635, 1951688035, 1634956133, 1953785088), JuceVstw(1131697253, 65543),
            vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "wavesfactory.spectre", "Spectre", "Wavesfactory", _XML_VSTW,
            1399870578, (1448301651, 1884582515, 1885692788, 1919221760), JuceVstw(1399870578, 66822),
            vst2_measured=STRUCTURAL_VERBATIM),
    partial(_plugin, "wavesfactory.trackspacer-2-5", "Trackspacer 2.5", "Wavesfactory", _XML_VSTW,
            1416311349, (1448301652, 1798452596, 1918985067, 1936744803), JuceVstw(1416311349, 132361),
            vst2_measured=STRUCTURAL_VERBATIM, vst2_name="Trackspacer25"),
    partial(_plugin, "wavesfactory.snarebuzz", "SnareBuzz", "Wavesfactory", _NO_VST3_SEEN,
            1399734906, (*JUCE_VST3_PREFIX, 1467172473, 1399734906)),
    # RC-20's patch is its key/value text.
    partial(_plugin, "xln.rc-20", "RC-20 Retro Color", "XLN Audio", _BOTH_SEEN,
            2019643971, (*JUCE_VST3_PREFIX, 2020372033, 2019643971), _TRAILER, vst2_measured=STRUCTURAL_VERBATIM),
)
# fmt: on

for _factory in _PLUGINS:
    register(_factory)
