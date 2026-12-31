# Architecture

How abletoolz's objects fit together, and the rules for adding to them. Read this before adding a class,
a module or a helper. If what you need isn't here, extend an existing object; a new object needs a role
this page doesn't already have. Terms are defined in the [glossary](../GLOSSARY.md); installing, mapping a
plugin and the rules a map's evidence follows are in [Developing abletoolz](DEVELOPMENT.md).

## Packages

The intended order, top to bottom. A package imports only the ones below it.

```
cli.py              parses arguments, runs jobs
run/                one set per job, batches of them in worker processes, and the report, console
                    lines and sidecar built from the same findings
plugins/            plugin identity, the XML of plugin devices, plugin maps, converters and plans
live_set/           AbletonSet, the open .als document, and one Domain per thing a set holds
samples/            the sample and plugin-file databases, and the lookup that relinks from them
formats/            bytes and XML codecs with no Ableton meaning: Live's gzipped XML, hex data, FXB banks
schema/             Live's names: Tag and Attr, generated settings enums, Live's own schemas per version
machine.py          where Live, plugins and abletoolz's own files live on this computer
```

## Open for extension, closed for modification

The plugin layer is a foundation that's built once. A new plugin extends it and never edits it.

```
closed (the foundation)                 open (what a plugin adds, in its own module)
catalog.py      Catalog, register       a PluginMap, registered
plugin_map.py   PluginMap, PluginFormat a Framing, if no existing one or Chain of them fits
framings.py     the shared framings     a FilePaths for its own patch layout
measured.py     MeasuredState           a Converter between two of its maps
conversion.py   lift, convert, lower    a Layout that recognises one of its builds
container/      the device XML          a migration verdict (CATALOG.add_migration)
plan/, run/     plans, reports
```

Test: adding a plugin touches only its vendor module and its tests. If it needs a change anywhere in the
left column, the foundation is missing an extension point: add that point once, generically, so the next
plugin doesn't need it. Never add a plugin's name, id or special case to a foundation file.

`all_plugins.py` imports every module in `state/` and `converters/` by itself, so a new vendor module
joins the catalog without editing it.

## The plugin layer

One plugin product is one `PluginMap`. Everything about a plugin hangs off it.

```
Catalog                                   every PluginMap, found by the id a device stores
└── PluginMap                             one plugin product
    ├── id, name, vendor, version, scope
    ├── vst2 / vst3 / au: PluginFormat    the plugin as one format hosts it
    │   ├── id: Vst2Id | Vst3Id | AuId    what makes the host load it
    │   ├── framing: Framing              how this format wraps the plugin's own patch
    │   ├── controller: ControllerState   what a VST3's second half holds (None: not measured, not written)
    │   ├── measured: MeasuredState       how sure we are, and how we know
    │   └── plan_name                     what a plan file calls this format
    ├── layouts: Layout...                recognise a build's patch by its bytes
    ├── file_paths: FilePaths | None      files the patch points at
    └── controls: Control...              named controls, each a stored field plus a Curve

Converter(source map id, target map id)   one plugin's patch into another plugin's patch,
                                          and which source controls land on which target controls
```

A saved patch has three layers, each with one home:

1. **How Live carries it.** `container/device.py` reads any format's info element into one `PluginDevice`
   and writes it back. A change within a format edits the existing element; a change of format rebuilds it
   ([ADR 0001](adr/0001-two-write-modes-for-plugin-devices.md)). `conversion.py` picks which: `as_format`
   for the same plugin in another format, `as_plugin` through a converter.
2. **How the plugin wraps it.** The format's framing turns the device's saved state into the plugin's own
   patch (`lift`) and back (`lower`). Converting is always: lift with the source framing, convert if the
   plugin changes, lower with the target's. A `lift` or `lower` that always refuses is marked `@refused`,
   and plans never offer a swap through it.
3. **What its values mean.** A byte map in the vendor's codec locates saved fields in the patch
   (`FixedByteMap` for fixed offsets), and `MappedState` reads and edits them by name.

A map is declared with `@register` in its vendor's module under `plugins/state/`. Each format's `plan_name`
(`serum_vst3`) is the word a plan file's `convert_to` takes; it's written by hand, because the names Live
shows aren't always what a musician would type, and duplicates fail when the catalog loads. A converter is
a function declared with `@converter(source, target, measured)` in `plugins/converters/`: it takes the
source plugin's patch and the selected program, and returns the target's. The docstrings in
`plugin_map.py`, `catalog.py` and `model.py` are the reference for each type.

### The strategy objects

Each slot above takes one of a small, fixed set of implementations. Vendor modules pick and combine them.
They don't write their own.

```
Framing (lift, lower)
    Verbatim                     the patch as saved
    Unseen                       nobody has seen this format's state: refuse both ways
    Prefix(header)               fixed words and/or a length before the patch
    Suffix(trailer)              fixed bytes after the patch (JUCE's private data, a bypass element)
    VstwBank(unique_id, version) the patch as the chunk of a one-program VstW bank
    Cut(magic, trailer)          keep the part before magic, add a trailer (FabFilter, iZotope)
    Chain(outer, inner)          apply inner, then outer
    Units(table)                 re-encode normalized values into the plugin's own units (FabFilter FabF)

ControllerState (build from patch)
    NoControllerState | ConstantControllerState(bytes) | SameAsProcessor(framing)

MeasuredState(rung, evidence, date)
    shared constants: UNMEASURED, STRUCTURAL_VERBATIM, STRUCTURAL_REFRAME, HOSTED_VERBATIM, HOSTED_REFRAME,
    MIGRATION_REFUSED; IDENTITY_ONLY is the scope of a map with nothing measured

FilePaths (read, rewrite)
    PathFields(find, encode=None)   find(patch) -> paths and where they sit; no encode means read only

Curve (normalized -> stored, stored -> normalized)
    Linear(a, b) | Exponential(low, high) | Steps(values) | Switch(threshold) | Points(samples)

Control(name, field, curve)       one knob: where it is stored and how its value maps
```

Examples of composing instead of writing a class:

```
JUCE VST3 that replaces the VST2   Chain(VstwBank(id, version), Suffix(JUCE_TRAILER))
JUCE VST3 alongside the VST2       Suffix(JUCE_TRAILER)
Kilohearts                          Prefix(u32 1, u32 length)
Soundtoys                           VstwBank(id, 1)
Waves shell 10/11                   Suffix(BYPASS_ELEMENT)
```

### Vendor modules

A vendor module holds data, plus the few classes that model that vendor's own patch bytes (a bank, a
program, a document). Nothing else.

```
# good: one row per plugin, one shared builder (state/longtail.py works this way)
_PLUGINS = (
    partial(_plugin, "vital.vital", "Vital", "Vital Audio", ...),
    partial(_plugin, "venn-audio.v-clip", "V-Clip", "Venn Audio", ...),
)
for _factory in _PLUGINS:
    register(_factory)

# bad: a builder function, constants and a module per vendor
def _vital(...) -> PluginMap: ...      # same body as _venn_audio, _oeksound, _eventide
_CHUNK = MeasuredState(...)            # a fourteenth copy of STRUCTURAL_VERBATIM
```

Plugins with no codec of their own (most JUCE builds, identity-only maps) are rows in one shared module by
shape, not a file each.

## The set layer

```
  apply_ops.py   describe.py        <- the doors: JSON in, JSON out
        |             |
      clips  devices  tracks  samples  plugins  transport
        |             |                              <- the domain: typed objects
      sections.py   sample_ref.py
        |                                            <- the mechanics: elements and ids
      xml_edit.py   persistence.py   settings.py   schema/
```

`live_set/document.py` is where the layers meet: `AbletonSet` owns the parsed tree and hands out one accessor per domain (`clips`, `devices`, `tracks`, `samples`, `plugin_files`, `files`, `plugins`, `transport`, and the callable `describe`). Accessors are the only way in; nothing reaches across to another domain's internals.

| `live_set` module | Layer | Job |
| --- | --- | --- |
| `describe.py` | door | a set as a tiered JSON document with clip content deduplicated into a pattern table |
| `apply_ops.py` | door | a JSON ops document validated whole, then run; one typed result per op |
| `clips.py` | domain | the MIDI note model, note reading and writing per schema generation, audio clips, arrangement placement |
| `devices.py` | domain | device chains per track, grafting a chain from a donor set, and `walk()` over every device of a kind, racks included |
| `tracks.py` | domain | every track, the main and cue tracks included, with their settings and their mixers'; view state, folding, colors, routing |
| `samples.py`, `sample_ref.py` | domain | sample references, missing-file checks and relinking; `sample_ref` holds the path shapes of each version |
| `plugin_files.py` | domain | the files plugin patches point at, through each plugin map's `file_paths` |
| `files.py` | domain | both kinds together: one check and one relink for every file a set points at |
| `plugins.py` | domain | the set's plugin devices and whether this machine can load them |
| `save_as.py` | domain | a copy for an older Live release and its report |
| `transport.py` | domain | the transport's settings, tempo and timeline length |
| `domain.py` | domain | the base every domain shares: the set it reads through, its version and its root |
| `sections.py` | mechanics | where clips live on a timeline: the `Events` lists, session slots, spans, the rules for clips crossing an edge, automation segments |
| `xml_edit.py` | mechanics | the set-wide Pointee id space, indentation, number formatting, remote bindings |
| `persistence.py` | mechanics | loading and saving, backup naming, file times |
| `settings.py` | mechanics | the one place a settings member meets the XML: resolves it for the set's version and fills list positions |

The rules it is built on:

- **Version differences live in two places and nowhere else.** A setting Live renamed or moved is one settings member that records every spelling, and `settings.resolve` picks the set's. Logic that genuinely differs by version gets a `@versioned` override, the way `clips.py` carries one `_note_attributes` per schema generation. Feature code never hardcodes a spelling or branches on a version number inline.
- **Readers and writers see the same clips.** Anything that finds arrangement clips goes through `sections.arrangement_events()`, so a reader never reports a clip no op can touch.
- **Ids are set-wide and Live checks them.** `Pointee`, every `*AutomationTarget` and `*ModulationTarget`, and `ControllerTargets.<N>` share one counter at `LiveSet/NextPointeeId`. A subtree grafted or cloned into a set is renumbered above it by `xml_edit.renumber_pointee_ids`, the only thing that does this. Clip-local ids, `KeyTrack/@Id` and `MidiNoteEvent/@NoteId`, are a separate space.
- **A write path is not done until Live has loaded it.** The version fixtures under `test/version_fixtures/skeletons/` are XML oracles that crash Live when opened; verify on a real set.
- **Sections are never trimmed.** A clip crossing a section edge is reported and left alone.
- **Nothing returns English to a program.** Writers answer with typed reports, and `run/console.py` renders the prose from the same fields.

The set model does not yet read locators, scenes or the time signature, so `transport.length()` assumes 4/4. `describe()` leaves out mixer settings and automation, which are reachable through `setting()` and `sections.py`.

## Rules

1. **Extend, don't modify.** A new plugin lives in its vendor module and touches no foundation file (see above).
2. **Search before you add.** Look for an object with the same role in this page and in the code. Use it,
   or extend it. Two classes named `Control`, `Bank`, `_Reader` or `_Cursor` in different modules is the
   bug this page exists to stop.
3. **Compose before you subclass or write a new class.** A new framing is a `Chain` of the ones above. A
   new kind of framing goes in `framings.py` with a line saying why the existing ones can't express it.
4. **No per-vendor builders.** Plugins of the same shape are rows passed to one builder.
5. **No local copies of shared values.** Measured states, JUCE ids and trailers, VstW headers and magic
   numbers live once, in `measured.py` or `framings.py`.
6. **Byte reading goes through one reader** in `formats/`. No private cursor classes.
7. **A Protocol only when two or more implementations exist.** One implementation is a plain class.
8. **Data stays data.** Prefer a frozen dataclass or a table over a function that builds one.
9. **Docs say what and why, briefly.** No dates, device counts or lab notes; that belongs in commits.

## Where the code is today

This page describes the target. Some of it isn't true yet: `PluginMap.controls` (controls live in vendor
modules today: `controls.py`, `arturia_v`, `pro53`, `korg_ms20`), `Prefix`, `Cut`, `Chain`, `Units`, `PathFields`,
the shared `Curve` set and the shared byte reader still exist as narrower classes (`LengthPrefixed`,
`WordThenLength`, `KeyscapeVst3`, `SoundtoysVstw`, `BypassTrailer`, `FfbsVst3`, `IzotopeVst3`, thirteen
`*Paths` classes, `Float32Affine`, `LinearTransfer`, `StepTransfer`, pro53's and korg_ms20's curves, four
private readers and sonic_charge's read helpers). The package order isn't true yet either: `live_set`
imports `plugins`, `samples` and `run`, and `plugins` imports `live_set` (`xml_edit`, `persistence`, `tracks`)
and `run`. New code follows the target; moving old code onto it is tracked work, done one object family at a
time with the catalog snapshot unchanged.
