# Knott v0 — Technical Specification

## 1. Goal

Knott is a local, file-first knowledge layer for AI agents.

The core principle:

> Markdown files are the source of truth.
> Knott adds structure, semantics, and validation without turning the knowledge base into an opaque database.

A Knott vault must remain useful without Knott itself:

- A human can browse it with a normal file manager.
- Markdown files are directly readable.
- Relations stay clickable in tools such as Obsidian (see §11).
- Git produces meaningful text diffs.
- The CLI is a tooling layer over the files, not the owner of the data.

The goal of v0 is to validate the core model:

```
typed Markdown entities + schemas + semantic relations
```

It is explicitly **not** the goal of v0 to build a full knowledge graph, semantic search engine, or ontology platform.

---

## 2. Technology

Python 3.12+, with a modern toolchain:

- `uv`, `pyproject.toml`, `src/` layout
- `pytest`
- `ruff`
- `mypy --strict`

The package name on PyPI is `knott` (free as of 2026-10-06). It must run as:

```sh
uvx knott ...
```

and as a regular dependency:

```sh
uv add knott
knott ...
```

CLI entry point:

```toml
[project.scripts]
knott = "knott.cli:app"
```

Libraries:

- Typer for the CLI
- Pydantic v2 for internal models
- PyYAML (`safe_load` / `compose` only) for YAML parsing

Prefer minimal dependencies.

### Architectural constraint

The CLI must not contain the core implementation. Keep a stable API boundary:

```
CLI  ──┐
       ├──▶  Knott API (api.py)  ──▶  core  ──▶  filesystem
Python ┘
```

A reasonable initial layout:

```
src/knott/
  __init__.py      # exports Knott and public result types
  cli.py           # thin Typer adapter
  api.py           # Knott class: open / validate / types
  models.py        # public result types (Issue, ValidationResult, ...)
  errors.py
  schema/
    loader.py      # concept files
    migrate.py     # .knott/schemas/ → .knott/concepts/
    models.py
    validator.py
  vault/
    discovery.py
    include.py     # the `include` key: the folders Markdown is read from
    entity.py
    links.py       # relation value parsing + path resolution
    files.py       # file value parsing + resolution (paths and connector URIs)
```

Exact module names are not important; the separation is.

The implementation is Python-first, but a future move of hot paths to Rust should stay possible. The only rule that follows from this in v0: **public API inputs and outputs are plain data** (`str`, `Path`, numbers, lists, and frozen dataclasses/Pydantic models made of those). Never expose PyYAML nodes or other internal parser objects. Do not build backend or plugin abstractions for this.

---

## 3. Vault

A vault is an ordinary directory that contains `.knott/`.

```
my-vault/
├── .knott/
│   ├── config.yaml
│   └── concepts/
│       ├── script.md
│       ├── transcript.md
│       └── feedback.md
├── scripts/
│   └── episode-42.md
├── transcripts/
│   └── episode-42.md
└── feedback/
    └── episode-42-review.md
```

Knott does not dictate where entity files live, unless a concept declares `path` (§7). Users organize Markdown however is useful to humans.

### Vault root

The vault root is the nearest directory, starting at the current working directory (or the path given to the CLI or API) and walking up, that contains a `.knott/` directory. If none is found, the CLI exits with code `2`.

### Vault config

`.knott/config.yaml` records the Knott version the vault was initialized with, and may name the folders knott reads Markdown from:

```yaml
knott_version: 0.1.0
include:
  - docs
  - notes/projects
```

- Only `knott init` writes it, and it writes only `knott_version`. `validate` and `types` never write any file.
- A missing `config.yaml` is fine. A malformed one is a configuration error (exit `2`).
- v0 does not compare this version against the installed one. No migration framework.

### Included folders

`include` is one folder or a non-empty list of folders. A folder is a vault-relative POSIX path, matched with regard to case; `.` is the vault root and a trailing `/` is ignored. A missing key is `include: .`: the whole vault. The key is edited by hand; no command writes it.

A file is **inside the included folders** when it is below at least one of them, at any depth: a test on the path alone. A `*.md` file directly in the vault root is inside them only when `.` is listed. **A Markdown file that is not inside the included folders is never an entity**, whatever its frontmatter says: knott does not read it, count it, list it, give it a `kid` or rewrite it.

- Every command that enumerates Markdown (`validate`, `validate --fix`, the `kid` index, cycles, reverse lookup, entity counts, `loops`, `migrate`, `list`, the files `mv` searches) uses the scanned set of "Entity discovery" below.
- A path reference to a file that is not inside the included folders is `relation-target-not-entity`, and the file is not read; one that does not exist stays `relation-target-not-found`. A `kid` carried only by such a file is `relation-target-not-found` and is never a duplicate.
- `knott validate FILE` reports `not-an-entity` for such a file. `refs`, `show`, and `mv` for its `SOURCE` and for a `DEST` that is not inside them, exit `2`. Each message ends with the reason: ``it is outside the included folders (`docs`); add its folder to `include` in .knott/config.yaml``, the folders in the order written.
- Not affected: finding the vault root; `.knott/`, whose concept, relation, connector and loop files are always loaded; `file` values, which may point at any file in the vault; and what knott does with a file in a hidden folder that is inside the included folders.

Each of these is a configuration error (exit `2`, one line on stderr naming the line of the entry, nothing read or written): a value that is not a string or a non-empty list of strings; an entry that is empty, starts with `/`, contains `\`, `*` or an empty segment, or has a `.` or `..` segment (a lone `.` is the root); a segment that starts with `.`; a folder that does not exist with that exact case or is not a folder; a folder that is a symbolic link or is reached through one.

```
error: invalid `include` in .knott/config.yaml:4: folder `doc` does not exist
```

### Entity discovery

Knott scans every `*.md` file under the included folders (the whole vault when `include` is not set), recursively, with these rules. The result is the **scanned set**:

- Skip any directory whose name starts with `.` (covers `.git`, `.knott`, `.obsidian`, …).
- Do not follow symlinked directories.
- `.gitignore` is not consulted in v0.
- Sort file paths so output is deterministic. A file below two included folders is in the set once.

A file is an **entity** if it has YAML frontmatter that is a mapping containing a `type` key. All other Markdown files (no frontmatter, or frontmatter without `type`) are ordinary notes and are ignored silently.

---

## 4. Concept discovery

No schema registry or manifest in v0.

Each type is defined by one **concept file**, discovered from:

```
.knott/concepts/**/*.md
```

Each concept file defines exactly one entity type. Its YAML frontmatter is the type's schema (§7). Its body is an optional template for entity bodies (§7). Directory structure inside `.knott/concepts/` is purely organizational: `.knott/concepts/podcast/transcript.md` may define `name: transcript`.

The canonical identity of a type is the value of `name`, not the filename or path. Two concept files with the same `name` produce a validation error that names both files. Concept files use `name:` rather than `type:`, so no tool mistakes one for an entity, and `iter_markdown` never scans `.knott/` anyway.

Reserved:

- `.knott/schemas/` is the pre-0.5 layout. If it exists, a run reports one `schema-legacy-layout` issue and stops: no concept files are loaded and no entities are checked, so the one issue isn't buried under `entity-unknown-type`. `knott migrate` (§14) converts it.

Relation definitions are discovered the same way from `.knott/relations/**/*.md`, one relation per file, identified by `name` (§9). So are loops, from `.knott/loops/**/*.md` (§27). So are connectors, from `.knott/connectors/**/*.md` (§8).

See `docs/decisions/0010-concept-files-and-reference-properties.md`.

---

## 5. Entity model

Every knowledge object is a Markdown file with YAML frontmatter:

```markdown
---
type: transcript
title: Episode 42 transcript
created_at: 2026-10-06
generated_by: whisper
derived_from: "[Episode 42 script](../scripts/episode-42.md)"
---
# Episode 42

Transcript content...
```

Conceptually:

```
frontmatter → structured metadata (properties: attributes and references)
body        → arbitrary Markdown, opaque to Knott in v0
```

Frontmatter parsing rules:

- Frontmatter starts with `---` on the first line (a UTF-8 BOM before it is tolerated) and ends at the next line that is exactly `---`. Both LF and CRLF line endings are accepted.
- A file that starts with `---` but has invalid YAML, or YAML that is not a mapping, is reported as an error (`entity-invalid-frontmatter`). Knott cannot tell whether it was meant to be an entity, so it does not skip it silently.

---

## 6. Entity type

Every entity has exactly one primary type, given by the reserved key `type`. Its value must be a string equal to the `name` of a discovered concept file.

No multiple types. A concept may extend one other concept (§7, Inheritance); the entity still names one type, its own. Connections to other concepts are expressed through relations.

---

## 7. Concept file format

A concept file's frontmatter is the schema: the type's name, a human-readable description, and its properties. Its body is a template for entity bodies:

```markdown
---
name: transcript
description: >
  Transcript of recorded spoken content.
properties:
  title:
    type: string
    required: true
    description: Human-readable title.
  created_at:
    type: date
  derived_from:
    type: reference
    target: script
    description: >
      The source artifact from which this transcript was produced.
---
# <!-- The episode title. -->

<!-- One paragraph: who speaks and what it covers. -->
```

Allowed keys:

| Level | Key | Required | Notes |
|---|---|---|---|
| top | `name` | yes | matches `^[a-z][a-z0-9_-]*$` |
| top | `description` | no | string |
| top | `extends` | no | the `name` of one other concept: this type's parent (see Inheritance) |
| top | `abstract` | no | `true`/`false`, default `false`: no entity may have this type |
| top | `kid` | no | `required`: every entity of this type must have a `kid` (§12) |
| top | `path` | no | a folder pattern, or a non-empty list of them: where entities of this type are stored (see Entity location) |
| top | `filename` | no | a mapping with `pattern` and `parts`: how entity files of this type are named (see Entity file names) |
| top | `properties` | no | mapping of property name → definition, in display order |
| property | `type` | yes | a scalar type in §8, or `enum`, `list`, `object`, `map`, `reference` or `file` |
| property | `required` | no | boolean, default `false` |
| property | `description` | no | string |
| property | `items` | with `type: list` | the definition of each item (`type`, `description`, nesting keys; no `required`) |
| property | `fields` | with `type: object` | non-empty mapping of field name → definition |
| property | `values` | with `type: map` | the definition of each value (`type`, `description`, nesting keys; no `required`) |
| property | `target` | with `type: reference` | a type name, a non-empty list of unique type names (self-reference allowed), or `any` (see Open references) |
| property | `relation` | no; `type: reference` only | the `name` of a relation definition (§9) |
| property | `options` | with `type: enum` | a non-empty list of unique strings, or a mapping of option → description (§8) |
| property | `accept` | no; `type: file` only | a non-empty list of unique lowercase extensions, no dot (§8) |

Schema rules:

- Unknown keys in a concept file's frontmatter are errors. Knott owns these files, so a typo such as `propertes:` must not pass silently. Three keys get a targeted message: `type` ("concept files use `name:`") and `attributes` / `relations` ("merged into `properties`; run `knott migrate`").
- A file with no frontmatter is `schema-invalid-yaml`.
- Top-level property names must not be `type` or `kid`. Fields nested inside an `object` may be.
- `items`, `fields`, `values` and `target` are allowed only with their own `type`, and are required there.
- `relation` is allowed only on a reference definition (§9); on a `list` or `map`, the error says to put it on `items` or `values`.
- A property whose shape is `reference`, at any depth, is a **relation** (§9–11). Every other property is an **attribute** (§8). They share one map, so a name can't be both.

### Inheritance

```yaml
# .knott/concepts/concept.md
name: concept
abstract: true
properties:
  title: { type: string, required: true }
  related:
    type: list
    items: { type: reference, target: concept }
```

```yaml
# .knott/concepts/tool.md
name: tool
extends: concept
properties:
  homepage: { type: string }
  made_by:  { type: reference, target: organization }
```

- `extends` names one other concept, the **parent**. A concept has at most one parent; any depth is allowed. The *ancestors* of a type are its parent, the parent's parent, and so on; its *subtypes* are every type that has it as an ancestor. Type `A` **is-a** `B` when `A` is `B` or `B` is an ancestor of `A`. An entity writes its own type (`type: tool`) and never names the parent.
- `abstract: true` marks a concept no entity may have as its `type` (`entity-abstract-type`, at the line of `type`, `field` = `type`; the message lists the concrete subtypes at any depth, sorted). Such an entity's properties are still checked. `abstract` is not inherited. An abstract type is a valid reference target, which makes it the way to name a group of types.
- **A child inherits** the parent's properties with every key: its effective properties are the inherited ones, root ancestor first, then its own, each in schema order. It inherits the body template when its own body is empty (the two are never merged), `path` and `filename` when it declares none (its own replaces the parent's), and `kid: required` (it cannot turn it off). `description` and `abstract` are not inherited.
- **A child only adds properties.** A property whose name an ancestor already declares is `schema-property-redefined` (`field` = `properties.<name>`, at the child's line): the child's definition is dropped and the inherited one stands. Two children of one parent may declare the same name.
- **Checks.** A non-string `extends` or a non-boolean `abstract` is `schema-invalid-field`, and the concept loads without the key. `extends` naming no loaded concept is `schema-unknown-parent` (the message lists the known types; a parent whose file did not load counts as unknown), and the concept loads as a root type. An `extends` cycle, a concept that extends itself included, is `schema-extends-cycle`, one issue per concept in the cycle, showing it (`` `a` → `b` → `a` ``); each of them loads without a parent, and a concept below the cycle keeps its chain up to the first concept in it.
- **References accept subtypes.** A reference with target `T` accepts an entity whose type is-a `T`; with a list, a type that is-a one of them. `target: concept` accepts `tool`; `target: tool` does not accept a plain `concept`. The message of `relation-target-type-mismatch` still names the declared targets. "Can target" has this meaning in §9, §10 and §27.
- **An issue on an inherited property** is reported on the entity as before, and its message ends with a line naming the declaring file: ``declared in .knott/concepts/concept.md (`tool` extends `concept`)``, or ``(`cli` extends `concept` through `tool`)`` for a farther ancestor.
- **Relation checks (§9).** An inherited property is checked once, at the concept that declares it. `relation-symmetric-mismatch`: the declaring concept is-a at least one of the property's targets. `relation-inverse-conflict`: the `inverse` must not equal a top-level property, own or inherited, of any concept the naming property can target, subtypes included; it is reported once per conflicting concept that declares the property.
- **Loops (§27).** A loop with `type: T` follows every entity whose type is-a `T`; its `property` and property needs may be inherited. An inverse need `<inverse>: U` is met by an entity whose type is-a `U`. Two loops that name the same `property`, on one type or on a type and its subtype, are `schema-duplicate-loop`. A loop on an abstract type is valid. `LoopEntity.type` is the entity's own type.

### Open references

`target: any` declares an **open reference**: its value may be any entity in the vault, of any type.

```yaml
properties:
  related:
    type: list
    items: { type: reference, relation: related, target: any }
  promoted_to: { type: reference, target: any }
```

- `any` is written alone, as a string. In a list (`[any]`, `[any, episode]`) it is `schema-invalid-field` at the line of `target`; the names beside it are kept and enforced, and a list left empty skips the type check, as with unknown targets. `target` stays required: a missing one does not mean `any`. Other spellings (`Any`, `"*"`) are `schema-unknown-target`.
- `any` is a reserved name: a concept file with `name: any` is `schema-invalid-field` at the line of `name` and defines no type.
- A value goes through every step of reference resolution (§11) except the type check, so `relation-target-type-mismatch` is never reported for it. The target must still be an entity. One whose type no concept defines, or is abstract, passes here and carries its own issue. Cardinality, `required` and nesting work as for any reference.
- An open reference can target every concept. `relation-symmetric-mismatch` is never reported for it; for `relation-inverse-conflict`, when a property naming the relation is open, the `inverse` must not equal a top-level property of any concept in the vault; a loop's inverse need `<inverse>: <type>` (§27) is valid when a property of that type names the relation and is open. `relation-cycle`, reverse lookup and `knott refs` are unchanged.
- `knott types --verbose` prints the target as written: `reference → any`. `OntologyAttribute.open` is `true` and `targets` is `[]`.

### Entity location

`path` names the folders a type's entities must be stored in. Without it, an entity can live anywhere.

```yaml
name: episode
path: episodes/*          # or a list: [specs, drafts/**]
```

- A pattern is matched against the entity's **folder**: the vault-relative POSIX path of its directory, `.` for the vault root. The file name is never part of the match. The entity is in the right place when its folder matches at least one pattern; otherwise it is `entity-misplaced`, reported at the line of `type`, with no `field`. The entity's other checks still run.
- A pattern is a `/`-separated list of segments, matched whole and with regard to case. `specs` is that folder only, not its subfolders. `*` is any run of characters inside one segment, also none (`episodes/*`, `drafts-*`). `**` is zero or more whole segments (`episodes/**` is `episodes` and everything below it; `**/specs` is a folder named `specs` at any depth). `.` is the vault root. No other character is special. One trailing `/` is ignored. A pattern that starts with `*` must be quoted (`path: "**/specs"`): YAML reads an unquoted leading `*` as an alias, and the file is then `schema-invalid-yaml`.
- Each of these is `schema-invalid-field` at the line of the pattern, `field` = `path`, and the concept loads without `path`: a value that is not a string or a non-empty list of strings; an empty pattern; one that starts with `/`, contains `\` or an empty segment, or has a `.` or `..` segment; `**` that is not a whole segment; the same pattern twice. An empty `path:` is the same as no key. A pattern that no folder matches is valid.
- `path` says where a type lives, not what a folder holds: other types and plain notes may share the folder.

### Entity file names

`filename` sets a pattern for the names of a type's entity files. Without it, any name is fine.

```yaml
name: spec
filename:
  pattern: "{number}-{slug}"
  parts:
    number:
      match: "[0-9]{4}"
      description: The next free number in specs/.
    slug:
      match: "[a-z0-9]+(-[a-z0-9]+)*"
      description: What the change does, in two to five lowercase words.
```

- `filename` is a mapping with closed keys: `pattern` (required; a non-empty string) and `parts` (part name → empty, or a mapping with the optional keys `match` and `description`).
- The pattern describes the file name without `.md`; the folder is never part of the match. Literal text is matched exactly, so nothing in it is escaped; a literal `{` or `}` cannot be written. A part is `{name}`, with `name` matching `^[a-z][a-z0-9_]*$`, used once. Every part in `pattern` is defined in `parts`, and every key of `parts` is used in `pattern`. A pattern with no parts is a fixed name. Quote `pattern` and `match` (`pattern: "{slug}"`, `match: "[0-9]{4}"`): YAML reads an unquoted leading `{` as a mapping and `[` as a list, so the value is `schema-invalid-field` or the file is `schema-invalid-yaml`. A part name YAML reads as a boolean (`no`, `on`, `y`) is quoted under `parts` too.
- `match` is a regular expression in Python `re` syntax that the part must match in full. Each part is matched on its own, so groups, flags and anchors in one `match` do not reach another. Without `match`, the part is any non-empty text. `description` tells whoever names the file, human or agent, how to fill the part; knott shows it and never interprets it.
- A name matches when the whole of it splits into the literal text and the parts, each part non-empty and matching its `match`. Knott checks that a split exists; it does not extract the parts. Matching regards case; the name is compared in Unicode NFC. A name that does not match is `entity-invalid-name`, reported at the line of `type`, with no `field`: `` `spec` files are named `{number}-{slug}.md` (number: `[0-9]{4}`, …), but this one is `loops.md` ``. Parts without `match` are left out of the parentheses. The entity's other checks still run, `entity-misplaced` included.
- Each of these is `schema-invalid-field` at its line, `field` = the key path (`filename.parts.slug.match`), and the concept loads without `filename`: a value that is not a mapping; an unknown key (with a "did you mean" suggestion); a missing or empty `pattern`; a `/` or `\` in the literal text; an unclosed, empty or invalid `{…}`; the same part twice; a part `parts` does not define, or a key of `parts` the pattern does not use; a `match` that is not a string, does not compile, or can match the empty string; a `description` that is not a string. An empty `filename:` is the same as no key.
- Knott never generates or changes a name.

### Body template

Everything after the closing `---` is the type's template, stored verbatim (`None` when blank). Agents, and later a `knott new` command, copy it when they create an entity. Knott never checks an entity's body against it. There is no placeholder syntax: write the sections as real headings, with a `<!-- … -->` comment under each that says what goes there. A heading whose text varies, such as the H1, holds a comment as its text. Comments stay out of Obsidian's reading view.

Concept files serve three purposes:

1. A machine-readable validation contract.
2. Human-readable semantic documentation.
3. Context an AI agent reads, and a body it copies, before creating or modifying entities.

---

## 8. Attributes

Attributes are properties whose values belong to the entity itself: every property that isn't a reference.

Scalar types and accepted YAML values (strict typing, no coercion beyond what's listed here):

| Type | Accepts | Rejects |
|---|---|---|
| `string` | YAML strings | numbers, booleans, dates (e.g. unquoted `42`, `no`, `2026-10-06`) |
| `integer` | YAML integers | booleans, floats |
| `number` | YAML integers and floats | booleans |
| `boolean` | `true` / `false` | everything else |
| `date` | YAML date (`2026-10-06`) or a string in ISO 8601 date form | datetimes |
| `datetime` | YAML timestamp or a string in ISO 8601 datetime form | plain dates |

Notes for implementers:

- In Python, `bool` is a subclass of `int` and `datetime` is a subclass of `date`. Check the exact type.
- PyYAML uses YAML 1.1, so unquoted `yes`, `no`, `on` and `off` parse as booleans. The error for a `string` field that holds a boolean should suggest quoting the value.

Rules:

- A key that is present with a `null` or empty value counts as absent.
- `required: true` means the key is present and not null.

### Enums

A property of shape `enum` is a string that must be one of the listed `options`:

```yaml
properties:
  gender: { type: enum, options: [m, f] }
  level:
    type: enum
    options:
      A1: Understands and uses familiar everyday expressions.
      A2:
```

- `options` is required: a non-empty list of unique strings, or a mapping of option → description (a string, or empty). An option is a non-empty string with no whitespace at either end. A non-string option (unquoted `no`, `1`, a date) is `schema-invalid-field` with a hint to quote it. `options` on another shape is `schema-invalid-field`. A duplicate key in the mapping form can't be detected.
- A value passes when it is a YAML string equal to an option: no trimming, no case folding. Another string is `attribute-unknown-option`; a value of another kind is `attribute-type-mismatch`, as for `string`. `null` and `""` are absent.
- The `attribute-unknown-option` message lists every option in concept order, and ends with `; did you mean …?` for the one option equal when case is ignored, else the closest spelling, else nothing.
- `enum` may appear anywhere a shape can; a list of enums picks several, and repeats are allowed.

See `docs/specs/0009-enum-properties.md`.

### Structured attributes

A property can also be a `list` (every item matches `items`), an `object` (exactly the declared `fields`; objects are closed) or a `map` (free string keys; every value matches `values`). Shapes nest to any depth:

```yaml
properties:
  senses:
    type: list
    required: true
    items:
      type: object
      fields:
        id: {type: string, required: true}
        ru: {type: string, required: true}
  forms:
    type: map
    values:
      type: map
      values: {type: string}
```

- Every nested value is checked against its definition. Problems give the full path in `field` (`senses[1].ru`, `forms.sg.acc`) and the nested line.
- An empty container of the declared kind (`[]` for a list, `{}` for an object or map) counts as absent, so a required list needs at least one item. An empty container of another kind is a type mismatch. List items and map values are never absent.
- An undeclared key in an object is `attribute-unknown-field`. A non-string map key is a type mismatch.
- A value of the wrong kind is reported once, without checking its contents.

See `docs/decisions/0008-structured-attributes.md`.

A `reference` (§9) or a `file` (below) may appear anywhere a shape can: list `items`, map `values`, or an object field.

Not in v0: sets of options shared between types, unions of scalar types, item counts, named reusable shapes, custom scalars, shapes that extend or compose other shapes.

### File properties

A property of shape `file` names a file without treating it as an entity: an mp3, a JSON file, a PDF, an image. The value is a **path**, for a file in the vault, or a **URI**, for a file kept elsewhere. Knott never reads a file's content and never fetches anything. A `file` is an attribute, not a relation: no edge in `knott view`, not listed by `knott refs`, not counted under "relations".

```yaml
properties:
  audio: { type: file, required: true, accept: [mp3, wav] }
  images:
    type: list
    items: { type: file, accept: [png, jpg] }
```

```yaml
audio: ../audio/episode-42.mp3
images:
  - "[the whiteboard](../img/episode-42-b.jpg)"
  - s3://talks/episode-42.png
  - gdrive:1AbCdEf
```

- `accept` is optional: a non-empty list of unique extensions, each `^[a-z0-9]+$` (no dot). It is checked for paths only. `accept` on another shape, and `target` or `relation` on a `file`, are `schema-invalid-field`.
- **Connectors.** A connector file, `.knott/connectors/**/*.md`, declares a URI scheme the vault allows. Closed keys: `name` (required; a lowercase URI scheme, `^[a-z][a-z0-9+.-]*$`, not `kid`) and `description`. The body is guidance, stored verbatim. A missing, invalid or reserved `name` is `schema-invalid-field` and defines no connector; an invalid `description` or an unknown key is `schema-invalid-field` and the connector still loads; two files with one `name` are `schema-duplicate-connector`, reported at the second in path order.
- **Value shape.** A shape that is `file`, or a list or map whose items are files at any depth, follows the rules for a shape that holds references (§11), with `file-missing` for `relation-missing` and `file-invalid-value` for `relation-invalid-value`. `type: file` holds exactly one string; several is a `list` with `file` `items`.
- **Resolving a value.** The steps run in order, and the first that fails reports the one issue for that value. `SCHEME` is `^[A-Za-z][A-Za-z0-9+.-]*:`.
  1. Trim the string.
  2. `[[…` is `file-invalid-value`. A Markdown link `[label](destination)`: remove a `<…>` wrapper; whitespace without a wrapper is `file-invalid-value`; a destination that matches `SCHEME` is `file-invalid-value`; otherwise percent-decode once, and the result is a path. Another value that starts with `[` is `file-invalid-value`. A plain value that matches `SCHEME` is a URI. Any other plain value is a path, taken literally.
  3. URI: the lowercased scheme is not `kid` (`file-invalid-value`); something follows the first `:` (`file-invalid-value`); a connector has that name (`file-unknown-connector`). The rest is opaque: not decoded, never compared, `#` and whitespace allowed.
  4. Path: not empty, no `#`, not absolute (`file-invalid-value`); inside the vault root, lexically and by real path (`file-outside-vault`); a regular file exists there with exact case (`file-not-found`, a folder included); its extension is in `accept` (`file-extension-mismatch`).
- A path is relative to the entity's directory. Any regular file in the vault passes, including a Markdown file, an entity, and a file in a hidden folder. The extension is the text after the last `.` of the name, lowercased; a name with no `.`, or only a leading one, has none.
- A file name with a colon is written with a leading `./` (`./a:b.json`), since `a:b.json` is a URI.

See `docs/specs/0008-file-properties.md` and `docs/decisions/0012-files-are-property-values.md`.

---

## 9. Relations

A relation is a semantic, directed reference from one entity to another:

```
transcript ── derived_from ──▶ script
```

Relations are properties of the **source** type (§7) whose shape is `reference`:

```yaml
properties:
  derived_from: { type: reference, target: script }
  recording_of: { type: reference, target: [episode, meeting] }
  sources:
    type: list
    items: { type: reference, target: script }
  speakers:
    type: list
    items:
      type: object
      fields:
        person: { type: reference, target: person }
```

- A `reference` shape can appear at the top level, as list `items`, as map `values`, or as an object field, at any depth.
- `target` is one type name or a list of them. An entity of any listed type passes.
- Only keys declared with a reference shape are relations. An undeclared key whose value looks like a path or link is ordinary metadata and is never checked, whatever its name.

### Relation definitions

A relation definition says what a link means, once, for every property that uses it: its name read from the target side (`inverse`), whether it goes both ways (`symmetric`), and whether it may form a cycle (`acyclic`). Each is one Markdown file, discovered from `.knott/relations/**/*.md` (subfolders are only for organisation; other file types are ignored):

```markdown
---
name: supersedes
inverse: superseded_by
acyclic: true
description: This entity replaces the target. The target stays as history.
---
<!-- Use when the old entity is no longer the current answer. For a partial change, use `amends`. -->
```

The frontmatter is the definition. The body is optional usage guidance, stored verbatim (`None` when blank), shown by `types --verbose` and `view`, and never checked against anything. Keys are closed:

| Key | Required | Value |
|---|---|---|
| `name` | yes | `^[a-z][a-z0-9_-]*$`. Relation names and concept names are separate namespaces. |
| `description` | no | string |
| `inverse` | no | a name, same pattern as `name` |
| `symmetric` | no | `true` / `false` (strict spelling), default `false` |
| `acyclic` | no | `true` / `false`, default `false` |

- `transitive` is reserved: `schema-invalid-field` ("reserved, not supported yet"). Any other key is `schema-invalid-field` with a "did you mean" suggestion. A file with a valid `name` is still registered when an optional key is invalid; that key is dropped.
- A file with no frontmatter, or invalid YAML, is `schema-invalid-yaml`. Two files with the same `name` are `schema-duplicate-relation`, reported at the second file in path order and naming both.
- A relation no property names is valid, and is listed by `types --verbose`.

A reference property names a relation with `relation:`:

```yaml
properties:
  supersedes: { type: reference, relation: supersedes, target: decision }
  affects:
    type: list
    items: { type: reference, relation: about, target: concept }
```

- `relation:` is allowed on a `reference` shape only, at any depth. On a `list` or `map` it is `schema-invalid-field` with "put `relation:` on `items`" (or `values`); on another shape, "only allowed when `type` is reference". Its value must be a string.
- The property keeps its own `target`, `required` and `description`. The relation declares no source or target types and never adds a key to a concept.
- A name no relation file defines is `relation-unknown`, at the `relation:` line. The reference still works as a plain reference.
- Many properties may name one relation, in one concept or across concepts, under any key names.

### Checks on definitions

Run on every command, after all concept and relation files are read. Only known targets are considered.

| Rule | Code | Reported at |
|---|---|---|
| Two relations declare the same `inverse` | `relation-inverse-conflict` | the second file's `inverse:` line, naming both |
| An `inverse` equals another relation's `name` | `relation-inverse-conflict` | the `inverse:` line |
| An `inverse` equals its own `name` | `relation-inverse-conflict`, suggesting `symmetric: true` | the `inverse:` line |
| An `inverse` equals a top-level property name of a concept that a property naming this relation can target | `relation-inverse-conflict`, naming the concept | the `inverse:` line, one issue per concept |
| `symmetric: true` with an `inverse` | `relation-symmetric-mismatch` | the `inverse:` line |
| `symmetric: true` with `acyclic: true` | `relation-symmetric-mismatch` | the `acyclic:` line |
| A property names a symmetric relation, but its own concept is not one of its known targets or a subtype of one (§7) | `relation-symmetric-mismatch` | the concept file's `relation:` line |

A nested field name (`speakers[].role`) never conflicts with an `inverse`, and neither does a property of a concept the relation's properties can't target.

### Cycles

For each relation with `acyclic: true` (and not `symmetric`) that some property names, knott builds one graph from the whole vault, lazily, once per run:

- Nodes are entities. Edges are references at properties that name the relation, at any depth, in any concept, that pass every check in §11, including the target-type check. Path and `kid:` references count the same. Entities with invalid frontmatter or an unknown type add no edges.
- Each strongly connected component with more than one entity, or an entity that references itself, is one `relation-cycle` issue. Cycles mixing two relations are not reported.
- The message names the shortest cycle from the component's entity with the smallest path (successors tried in path order): "`supersedes` must not form a cycle: decisions/0011.md → decisions/0012.md → decisions/0011.md". It is reported at the first entity on that cycle, in path order, that is in the run's scope, at the line of its reference to the next entity (the first in schema order when there are several); `field` is that property's full path.
- A scoped run reports a cycle when at least one entity of its component is in scope. If none of the named cycle's entities is, the cycle is taken from the component's smallest in-scope entity and reported there.

See `docs/specs/0006-relation-definitions.md`.

---

## 10. Relation storage

Relations are stored only on the source side. The script does not get an inverse `derived_from`. This avoids duplicated state, sync problems, and unclear ownership of a relation.

Reverse navigation is computed, never stored: `knott refs` (§14) and `Knott.refs()` (§21), or Obsidian backlinks. A relation's `inverse` (§9) is a label for reading the link from the target side, not a property.

### Reverse lookup

Reverse lookup collects, for one entity E, every reference in the vault that resolves to E. Only declared reference properties count. A reference that resolves to E but fails the target-type check is still listed, because it still points at E; `validate` reports the mismatch separately.

References are grouped by a **label**:

| The referring property | Group label | Kind |
|---|---|---|
| names a relation with an `inverse` | the inverse, e.g. `superseded_by` | `inverse` |
| names a symmetric relation | the relation's name, e.g. `related` | `symmetric` |
| names a relation without `inverse`, not symmetric | `← <name>`, e.g. `← about` | `relation` |
| names no relation, or an unknown one | `← <type>.<path>`, e.g. `← guide.concepts[]` (path notation as in `references()`) | `property` |

- Properties from different concepts that name the same relation share one group.
- Symmetric groups also include E's own outgoing references at properties naming that relation. Each linked entity appears once, with direction `in` (only the other side stores it), `out` (only E stores it) or `both`. Storing a symmetric link on both sides is valid and is never reported. `field` and `line` say where the link is stored: the linked entity's (first, in schema order) reference for `in` and `both`, E's own for `out`. A self-reference at a symmetric property is `both`.
- A relation that is both `symmetric` and has an `inverse` is grouped by its inverse. Two relations that declare the same `inverse` give two groups with the same label, one per relation.
- Groups are ordered: `inverse`, `symmetric` and `relation` groups by label (then relation name), then `property` groups by label. Within a group, references are ordered by source path, then field in schema order (list items in list order); symmetric groups by linked entity's path.

---

## 11. Relation references

Relations use **relative filesystem paths** by default. A reference may also name an entity by its `kid` (§12).

### Value shape

Cardinality is strict. `type: reference` holds exactly one reference. Several is `type: list` with reference `items`:

```yaml
# reference: one, plain path
derived_from: ../scripts/episode-42.md
```

```yaml
# reference: one, Markdown link
derived_from: "[Episode 42 script](../scripts/episode-42.md)"
```

```yaml
# list of reference
sources:
  - ../scripts/episode-42.md
  - "[Notes](../notes/episode-42-notes.md)"
```

| Value | `reference` | `list` of `reference` |
|---|---|---|
| `null` / `""` | absent | absent |
| `[]` | `relation-invalid-value` | absent |
| `{}` | `relation-invalid-value` | `relation-invalid-value` |
| string | resolved | `relation-invalid-value` ("write it as a list of references, even for one") |
| list | `relation-invalid-value` ("declare `type: list` with reference `items` for several") | each item resolved; a null or empty item is `relation-invalid-value` |

A `required: true` reference that is absent is `relation-missing`, and so is a required list or map of references. `required: true` on a list means at least one item. Obsidian templates often leave properties blank, which is why `null` and `""` count as absent.

Each reference is a string in one of two forms:

1. **Plain path**: `../scripts/episode-42.md`
2. **Markdown link**: `[label](../scripts/episode-42.md)`. Knott ignores the label. The destination may be wrapped in `<…>` and may be percent-encoded (`%20`). It must be quoted in YAML.

The Markdown-link form is the recommended one for vaults opened in Obsidian. Since Obsidian 1.11, Markdown links in text and list properties are clickable and are updated when the target is moved or renamed. Plain paths are not clickable in Obsidian. Wikilinks (`[[…]]`) are not supported in v0, because they resolve by note name rather than by relative path.

For vaults edited in Obsidian, document these settings:

- Files & links → *New link format*: **Relative path to file**
- *Use [[Wikilinks]]*: **off**

With other settings, Obsidian may rewrite links on rename into forms that `knott validate` rejects. That is the intended safety net.

### Resolution and checks

Each reference is resolved relative to the directory of the file containing it. Each step must pass, and each failure is reported separately:

```
value has the declared shape (table above)        → relation-invalid-value
  (an unquoted [[x]] parses as a nested list and fails here; the error
   suggests quoting the value)
reference parses as a plain path or Markdown link → relation-invalid-value
  (URL schemes, #fragments, absolute paths, and destinations not ending
   in .md are rejected here)
resolved path stays inside the vault root          → relation-target-outside-vault
target exists, with exact case matching            → relation-target-not-found
target is a Knott entity                           → relation-target-not-entity
target's type is-a one of the property's targets   → relation-target-type-mismatch
                                                     (skipped for `target: any`, §7)
```

A reference written `kid:<uuid>` skips the path steps. It must be a canonical lowercase UUID (`relation-invalid-value`; a `[label](kid:…)` link is rejected too), exactly one entity must have that `kid` (`relation-target-not-found`, or `relation-target-ambiguous` when several do), and then the type check runs as above.

Use exact case matching so results are the same on case-insensitive filesystems (macOS) and case-sensitive ones (Linux).

An unquoted `[label](path)` is not valid YAML, so it surfaces as `entity-invalid-frontmatter`. That error should also suggest quoting the value when the failing line looks like a Markdown link.

Issues give the full path in `field` (`speakers[1].person`, `sources[0]`) and the line of the nested key or item. A type-mismatch message names every allowed type (``expects target type `episode` or `meeting` ``).

---

## 12. Stable identity: `kid`

Every entity may carry a knott-managed identity that survives moves and renames:

```yaml
type: lexeme
kid: 3f2b8c1e-9d4a-4c2e-b7f1-0a6d5e9c8b21
```

- `kid` is a reserved top-level key, like `type`. Its value is a canonical lowercase UUID (any version; knott generates v4). Other spellings are `kid-invalid`, and the message gives the canonical form.
- It is optional unless the concept file says `kid: required` (`kid-missing`).
- It is unique across the vault, whatever the type. A duplicate is reported once (`kid-duplicate`), on the first claimant by path, naming every claimant. A scoped run reports a duplicate only if one of its claimants is in scope.
- `knott mv` never changes a `kid`, and a `kid:` reference survives a move unchanged (§14).
- `knott validate --fix` inserts `kid: <uuid4>` into every in-scope entity without a `kid` key: one line, after `type:` (or before the closing `---`), with the rest of the file unchanged, re-parsed before it is written. It never changes an existing `kid`, including duplicates. This is knott's only edit to user files.
- References may name an entity as `kid:<uuid>` (§11), at any depth. Markdown links remain the default.
- Resolution stays behind `resolve_reference()` in `vault/links.py`. The `kid` index is built once per run, only when a run needs it. Within a run, each reference is resolved once and each directory is listed once for the exact-case check; nothing is kept between runs.

A `kid` does not detect two entities describing the same concept. See `docs/decisions/0009-kid-identity.md`.

---

## 13. Validation

Validation is the primary feature of v0. A run loads all concept files, then the relation, connector and loop files, then validates entities. If `.knott/schemas/` exists, the run reports only `schema-legacy-layout` (§4).

### Schema validation

- Each concept file has frontmatter, which is valid YAML and a mapping.
- `name` is present and well-formed. No unknown keys (§7).
- Each property has a known `type`; `list`, `object`, `map` and `reference` have their nested key, recursively valid.
- An `enum`'s `options` are a non-empty list or mapping of unique string options (§8).
- Each name in a reference's `target` names a discovered type (`schema-unknown-target`, one issue per unknown name, `field` = the full key path such as `properties.sources.items.target`). Unknown names are dropped from the target list. If none is left, values are still checked for shape and resolved, but the target-type check is skipped.
- `extends`, when present, names a loaded concept (`schema-unknown-parent`) and forms no cycle (`schema-extends-cycle`); `abstract` is a boolean; no property repeats an ancestor's (`schema-property-redefined`; §7).
- `kid`, when present, is `required`.
- `path`, when present, is a folder pattern or a non-empty list of unique ones (§7).
- `filename`, when present, is a well-formed pattern whose parts are all defined and used (§7).
- No duplicate `name` across files (`schema-duplicate-type`).
- No top-level property named `type` or `kid`.
- A `file`'s `accept` is a non-empty list of unique lowercase extensions (§8).
- Connector files are well-formed, with unique names (`schema-duplicate-connector`; §8).
- Loop files are well-formed, with unique names and properties (`schema-duplicate-loop`), and name things that exist (`loop-invalid-target`; §27).
- Relation files are well-formed, with unique names (`schema-duplicate-relation`); every `relation:` names one (`relation-unknown`); the checks on definitions pass (`relation-inverse-conflict`, `relation-symmetric-mismatch`; §9).

### Entity validation

- `type` is the `name` of a discovered concept file (`entity-unknown-type`) that is not abstract (`entity-abstract-type`, §7).
- Location: when the concept declares `path`, the entity's folder matches one of its patterns (`entity-misplaced`, §7).
- File name: when the concept declares `filename`, the name matches its pattern (`entity-invalid-name`, §7).
- `kid`: present when the schema requires it (`kid-missing`), a canonical UUID (`kid-invalid`), and unique (`kid-duplicate`).
- Attributes: required ones are present (`attribute-missing`) and values match their type (`attribute-type-mismatch`), at every nesting level. An `enum` value is one of its options (`attribute-unknown-option`). Declared objects have no undeclared keys (`attribute-unknown-field`).
- References, at every nesting level: checked as in §11. A list or map whose items are references uses the `relation-*` codes.
- Files, at every nesting level: checked as in §8. A list or map whose items are files uses the `file-*` codes.
- No relation with `acyclic: true` forms a cycle (`relation-cycle`, §9).
- An entity at a stage of a loop meets the needs of that stage and of every earlier one (`loop-stage-unmet`, §27).
- Undeclared top-level keys are allowed and not checked. Strict schemas may come later.

For example, this stays valid even though `some_personal_metadata` is not in the schema:

```yaml
type: transcript
title: Episode 42
created_at: 2026-10-06
some_personal_metadata: foo
```

### Scope of a run

- `knott validate` (no args) checks every concept file and every entity.
- `knott validate PATH...` always checks every concept file, because entity checks depend on them. Entity checks cover only the given files, or the entities under the given directories. Relation targets outside those paths are still read to check their type. File values are resolved only for the entities in scope.
- An explicitly given file that is not an entity is an error (`not-an-entity`); so is one that is not inside the included folders (§3). A given directory with no entity of the scanned set is not an error.

---

## 14. CLI

Keep the CLI deliberately small:

```
knott init [PATH]
knott validate [PATH...] [--fix]
knott types [NAME...] [--verbose] [--tree]
knott migrate [PATH]
knott version
knott skill install [PATH]
knott view [PATH]
knott refs PATH
knott list [TYPE]
knott show PATH
knott export [TYPE]...
knott mv SOURCE DEST
knott loops [NAME]
```

### `knott init [PATH]`

Creates `.knott/concepts/` and `.knott/config.yaml` in `PATH` (default: cwd). No content directories and no concept files.

If `.knott/` already exists, it changes nothing, prints that the vault is already initialized, and exits with code `0`.

### `knott validate [PATH...]`

See §13 for scope and §20 for output. `--fix` first gives a `kid` to every in-scope entity that has none (§12), prints `+ kid  <path>` for each, then validates. With `--format json`, the output gains `"fixed": [{path, kid}]`.

### `knott types`

Prints discovered type names, one per line, sorted:

```
feedback
script
transcript
```

If schema errors exist, `types` still prints the types it could load, writes the errors to stderr, and exits with code `1`.

`--verbose` adds, per type: the concept file path, the description, `extends: <parent>`, `abstract: yes` and `subtypes:` (the direct children, sorted) when they apply, `kid: required` when set, `template: yes|no`, `path:` with the folder patterns joined by ` | ` when the concept declares any, `filename:` with the pattern and `.md` when the concept declares one, followed by one line per part (name, `match`, description, in columns), `references:` with the path of every reference at any depth (`[]` for list items, `.*` for map values, `.field` for object fields, or `none`), and the properties with nested shapes indented. An inherited template, `path`, `filename` or `kid: required` ends with `(from <type>)`, naming the ancestor that declares it. The properties come in one `properties (from <type>):` block per ancestor that declares any, root first, then `properties:` for the type's own; `references:` lists inherited and own references, in that order. A reference shows `→ target | target`; a target no concept defines is marked `(unknown)`. A reference that names a relation shows it after the type, as part of the type column: `affects  list of reference → concept  (about)`; a name no relation file defines is not shown. A `file` shows the extensions it accepts: `audio*  file .mp3 | .wav`, `images  list of file .png | .jpg`. An `enum` shows `enum`, and its options on lines under the property, indented by two more spaces: one line `one of: m | f` when no option has a description, else one line per option, `<option>: <description>` or the option alone.

After the types, a `relations:` section lists every relation, sorted by name: on one line, indented by two spaces, the name, then `inverse: <x>`, `symmetric`, `acyclic` as they apply, separated by two spaces; then the description and the guidance, each line indented by four spaces (blank lines kept empty). Relations are separated by a blank line. A vault without relations has no `relations:` section. From `tests/fixtures/relation-refs`:

```
relations:
  about  inverse: discussed_in
    The source discusses the target.

  cites

  related  symmetric
    The two entities are worth reading together.
    Store the link on either side.

  supersedes  inverse: superseded_by  acyclic
    This entity replaces the target.
    <!-- Use when the old entity is no longer the current answer. -->

    For a partial change, use `amends`.
```

After the relations, a `connectors:` section lists every connector, sorted by name, in the same format: the name indented by two spaces, then the description and the guidance indented by four. A vault without connectors has no `connectors:` section.

After the connectors, a `loops:` section lists every loop (§27), sorted by name: `<name>  <type>.<property>` indented by two spaces; then, each line indented by four: the description, `stages: a → b → c`, `exits: x | y` when there are side exits, `<stage> needs: <items>` for each stage with needs (a property need is its name, an inverse need is `<type> in <inverse>`), the loop's guidance, and each stage's guidance under a `## <stage>` line. A vault without loops has no `loops:` section.

`--tree` (`-t`) prints the types as a tree instead: the types with no parent, sorted by name, each followed by its direct subtypes, sorted, at any depth. A concept whose parent is unknown or part of a cycle is a root. It counts entities, so it reads every Markdown file of the scanned set (§3), as `view` does; plain `types` reads concept files only. Exit codes and stderr are those of `types`.

```
$ knott types --tree
concept            12  concepts
note                3
record (abstract)
├─ decision        12  decisions
└─ spec            14  specs
```

A row is `<prefix><name>[ (abstract)]  <count>  <path>`. The prefix is empty for a root; otherwise one segment per ancestor below the root (`│  ` when that ancestor has a later sibling, three spaces when not), then `├─ `, or `└─ ` for the last child. The count is the number of entities whose `type` is exactly this type, right-aligned; an abstract type has none and the column is blank, also when entities wrongly name it; when every type is abstract there is no count column. The path is the type's `path` patterns, own or inherited, joined with ` | `, left out when it has none. The label is padded to the widest label, columns are separated by two spaces, and no line ends in spaces.

`--tree --verbose` follows each row with the description on one line (every run of whitespace becomes one space; left out when there is none) and `adds: ` with the top-level properties the type declares itself, in schema order, joined with `, `, a required one ending in `*` (left out when it declares none). A detail line starts with the row's ancestor segments, then `│  ` when the row is not the last child (three spaces when it is, nothing for a root), then `│  ` when the type has subtypes (three spaces when not). The `relations:`, `connectors:` and `loops:` sections are not printed with `--tree`.

```
$ knott types --tree --verbose
concept            12  concepts
   A core idea in Knott's model. Read concepts first to understand what the other documents refer to.
   adds: title*, summary*, spec_section, related
note                3
record (abstract)
│  Anything with a title and a date.
│  adds: title*, created_on*
├─ decision        12  decisions
│     Why a choice was made.
│     adds: status*, supersedes
└─ spec            14  specs
      The exact behaviour one change adds or alters.
      adds: status*, realizes, decisions, concepts
```

`knott types NAME...` prints, for each named type in the order given (a repeated name once), the block `--verbose` prints for it, then, when the type has a template, own or inherited, a line `  template body:` and the template verbatim, each line indented by four spaces and blank lines left empty. Types are separated by a blank line. An abstract type is allowed; subtypes are not expanded. After the types come the sections of `--verbose`, each entry formatted and ordered as there and a section with no entry left out, limited to what the named types use: `relations:` holds the relations named by a reference property of a named type, own or inherited, at any depth; `connectors:` holds every connector when a named type has a `file` property at any depth, else none; `loops:` holds the loops whose `type` is a named type or one of its ancestors. `--verbose` changes nothing. A name with `--tree` is a usage error. A name no concept defines is a usage error that lists the known types, and nothing is printed: ``error: no type named `intnet` (known types: `command`, `concept`, …)``. Exit codes are those of `types`; the legacy layout is reported before the names are checked.

```
$ knott types intent
intent  (.knott/concepts/intent.md)
  Something we want knott to do but have not specified yet: …
  template: yes
  path: intents
  references: concepts[]
  properties:
    title*        string
    status*       string                       open or dropped. …
    raised_on*    date
    github_issue  integer                      The GitHub issue where it is discussed, if any.
    concepts      list of reference → concept  Concepts the intent would change.
  template body:
    # <!-- The intent as a short phrase, the same text as `title`. -->

    ## Need

    <!-- Who needs what, and what they do today without it. No solution yet. -->
    …
```

### `knott migrate [PATH]`

Converts a pre-0.5 vault. Reads every `.knott/schemas/**/*.yaml` with the safe loader (the parser limits of decision 0007 apply) and writes `.knott/concepts/<same relative path>.md`:

- `type` → `name`; `description` and `kid` are kept.
- `attributes`, then `relations`, merge into `properties`, in file order.
- A relation becomes `{type: reference, target, description}`, or `{type: list, required, description, items: {type: reference, target}}` when any entity of that type stores a list in that field.
- Output is block-style YAML in source key order; multi-line descriptions are folded (`>`). The body is empty.

It refuses (exit `2`, nothing written) when there is no `.knott/schemas/`; a legacy file is unreadable, not UTF-8, not valid YAML, has unknown keys, or declares a name as both attribute and relation; a target `.md` already exists, or a non-folder sits where one of its folders would go; `.knott/schemas/` is a symbolic link; or `.knott/schemas/` holds a non-hidden file that isn't `.yaml` (the folder is deleted afterwards). If writing a concept file fails (`OSError`), the files and folders written so far are removed and it exits `2` with nothing changed. If only deleting `.knott/schemas/` fails, the written concept files are kept (the delete may have removed legacy files already) and it exits `2`, asking the user to delete the folder by hand. On success it writes every file, deletes `.knott/schemas/`, then validates and prints:

```
+ .knott/concepts/compilation.md
+ .knott/concepts/script.md
  list of reference: compilation.sources
- .knott/schemas/

<the validate output>
```

The exit code is the validation exit code. `migrate` writes only inside `.knott/`, knott's own configuration, so it never edits entities.

### `knott version`

Prints the installed Knott version.

### `knott view [PATH] [-o FILE] [--no-open]`

Writes the vault's ontology (types, properties, templates, references, entity counts) as one self-contained static HTML page and opens it in the browser. No server and no network. Each reference is an edge per known target, labelled with its path; it is drawn as required only when every step on its path is required. Targets no concept defines get no edge and are marked `(unknown)` in the type's panel. A type that declares `path` shows its folder patterns in the panel; each type in the embedded data has `entity_paths`. A type that declares `filename` shows the pattern and its parts there; each type has `filename`. **Open references (§7).** No edge is drawn for one. The declaring type's box carries one mark, `→ any`, followed by `×N` when it declares several; its tooltip lists them (`related[] (related)`, `promoted_to`). A type that only inherits an open reference has no mark. A header toggle, `Open references (N)`, hidden when the vault has none, highlights every type with a mark and dims the rest; it is off at first and not remembered. The panel shows `→ any` in the property table and under "References out", and "Referenced by" in every type's panel ends with a group `from anywhere · N`, folded at first, with one row per open reference in the vault. In the Relations panel a row of a defined relation reads `<type>.<property path> → any`, and inline open references form one group headed `→ any`. In the embedded data a reference attribute and a `reference_properties` row gain `open`; `edges` has no entry for an open reference and `referenced_by` is unchanged. **Inheritance (§7).** A reference is drawn once, from the type that declares it to each declared target; a child draws no edge for an inherited reference. "Is a" is its own edge, from child to parent: thin, grey, solid, with a hollow triangle at the parent and no label. In the Layered layout a child sits in the layer after its parent. An abstract type has a dashed border, its name in italics, and `abstract` where the entity count would be. Hovering a type highlights its own edges and the reference edges of its ancestors. A type with subtypes has a `▾ N` mark (N subtypes at any depth); clicking it hides them and shows `▸ N`. While they are hidden, an edge to or from a hidden type is drawn at the folded ancestor, edges that then share source, target and label are drawn once (required if any is), and one that starts and ends at the folded type is a self-reference. A header button, `Fold subtypes` / `Unfold subtypes`, applies to every family and is hidden when no type has a parent; it reads `Unfold subtypes` when no type on screen still shows its subtypes. The page starts unfolded and remembers the folded types per vault. The panel shows `extends <parent>`, `abstract` and `subtypes: …` under the name, marks an inherited property, reference or loop with `from <type>`, ends a "Referenced by" row that reaches the type through an ancestor with `via <ancestor>`, and follows the entity count with `N with subtypes`. On the Loops board a card of a subtype entity shows its type after the path. In the embedded data each type gains `extends`, `abstract`, `ancestors`, `subtypes`, `inherited` and `count_with_subtypes`, each top-level attribute `inherited_from`, `edges` and `reference_properties` hold each property once at its declaring type, `inheritance` lists `{child, parent}`, and a `referenced_by` row gains `via`. A reference that names a relation is labelled with the relation's name instead of its path; the type's panel shows the path with the relation in parentheses under "References out", and, under "Referenced by", every reference property (any depth, any type, T included) whose known targets include the type, grouped and labelled as in reverse lookup (§10), each row `<source type>.<property path>`. A "Relations (N defined · M inline)" button in the header, hidden when both counts are 0 (a zero part is left out), opens a panel with two sections. "Defined" lists every relation with its keys, description, guidance (HTML-escaped, folded under "When to use it") and the properties that name it, each `<type>.<property path> → <targets>`. "Inline" lists every reference property that names no relation file, one row per property as `<type>.<property path>`, grouped by its targets, largest group first. The embedded data has `relations`, a `relation` key on each edge, `referenced_by`: a list of `{type, groups}`, each group `{label, kind, relation, references: [{type, path, required}]}`, and `reference_properties`: a list of `{type, path, relation, targets, unknown_targets, required}`, one per reference property, `relation` being `None` for an inline one. A `file` property shows the extensions it accepts in the property table and draws no edge; the embedded data also has `connectors` and, on each attribute, `accept`. An `enum` shows its options under the property; each attribute has `options`, a list of `{value, description}`. A type's panel has a **Loops** section when a loop follows it: the loop's name, the stages with entity counts, and each stage's needs. A "Loops (N)" button in the header, hidden when no loop loaded, opens a board over the diagram, one loop at a time: a dropdown switches, and the URL hash `#loop=<name>` opens one directly. Columns are the stages on the path, then the side exits (dimmed), then `no stage` when it has entities; a column header shows the entity count and, when clicked, the stage's needs and guidance (HTML-escaped). Each entity is a card: its title, its vault-relative path as text, its unmet needs (the card is marked) and its missing for next, or `ready`, as `knott loops` words it. The embedded data has `loops`, the loop definitions, and `loop_reports`, the reports of `knott loops --format json`, so the page holds the title, path and `kid` of every entity whose type has a loop, and nothing else about entities. Cards are not links. An `Outline` button in the header, before `Relations`, opens a panel on the left with the types as the tree of `knott types --tree`, always fully expanded: one row per type, indented by depth, with its entity count at the right edge (none for an abstract type, whose name is in italics) and its description as the tooltip. The diagram keeps the remaining width. Hovering a row highlights the type as hovering its box does, and hovering a box marks its row; for a type hidden by a folded ancestor, that ancestor's box is highlighted. Clicking a row selects the type as a click on its box does, after unfolding the ancestors that hide it; the row stays marked while the type is selected. A loop board covers the outline. Whether the outline is open is remembered in `localStorage`; no URL hash sets it. It adds nothing to the embedded data. Schema errors still produce a page, with a note to run `knott validate`; a vault that still has `.knott/schemas/` prints the `schema-legacy-layout` issue to stderr, writes no page and exits `1`; a vault with no types exits with code `2`. See `docs/commands/view.md`.

### `knott loops [NAME] [--format text|json]`

Read-only (§27). The vault is found from the current directory. Unmet needs and missing items never change the exit code.

Without `NAME`: one line per loop, sorted by name, in three columns padded to their widest value and separated by two spaces: the name, `<type>.<property>`, and the counts, joined by ` · `: `<stage> <N>` for each stage on the path, then the side exits in the enum's order inside one pair of parentheses, then `no stage <N>` when N is not 0.

```
episode-production  episode.status  idea 0 · planned 1 · recorded 1 · published 1 · (dropped 1) · no stage 1
```

With `NAME`: each stage on the path that has entities, as a heading line; under it each entity's path indented by two spaces, in path order; under an entity, indented by four, one line `✗ needs …` per unmet need (worded as in `loop-stage-unmet`), then `next: <stage> — missing <items>`, or `next: <stage> — ready` when nothing is missing and the entity has no unmet need, or `next: <stage> — after this stage's needs` when nothing is missing there but it has one (no `next:` line at the last stage). Then each side exit that has entities, then `no stage`, each with its entities' paths.

```
planned
  episodes/ep-002/episode.md
    next: recorded — missing recorded_at, transcript in materials
published
  episodes/ep-003/episode.md
    ✗ needs `recorded_at`
```

`--format json` prints `{"loops": [LoopReport, …]}` (§21), with or without `NAME`. A vault with no loops prints nothing in text form. `NAME` that no loaded loop has: `error: no loop named <NAME>`, exit `2`. If schema errors exist, it still prints the loops it could load, writes the errors to stderr, and exits `1`, as `types` does.

### `knott refs PATH [--format text|json]`

Lists every reference that points at one entity (reverse lookup, §10). `PATH` is an entity file (relative to the current directory) or `kid:<uuid>`. The vault is found from PATH's location, or from the current directory for `kid:`.

```
$ cd docs && knott refs concepts/kid.md
concepts/kid.md  concept

discussed_in
  decisions/0009-kid-identity.md  decision    affects[0]
  issues/kid-duplicate.md         issue_code  about
  issues/kid-invalid.md           issue_code  about
  issues/kid-missing.md           issue_code  about

related
  concepts/entity.md                concept  related[0]  →
  concepts/reference-resolution.md  concept  related[1]  →
  concepts/schema.md                concept  related[2]  →

← spec.concepts[]
  specs/0004-kid-identity.md  spec  concepts[0]
```

- The header line is the entity's vault-relative path, two spaces, and its type. Each group is preceded by a blank line, then its label, then one line per reference indented by two spaces: path, type, field, and, in symmetric groups, the direction `←` (in), `→` (out) or `⇄` (both). Within a group, every column but the last is padded to the group's widest value plus two spaces; lines have no trailing spaces.
- An entity nobody references prints its header line, a blank line and `no references`.
- `--format json` prints `{"entity": {path, type, kid}, "groups": [{label, kind, relation, references: [{path, type, kid, field, line, direction}]}]}`. `relation` is `null` for `property` groups; `direction` is always `in` outside symmetric groups.
- `refs` does not validate. Schema issues don't stop it; it works with the concepts and relations that loaded.
- Exit codes: `0` on success, including no references. `1` when the vault has the legacy layout (`schema-legacy-layout` on stderr). `2` when PATH doesn't exist, isn't inside the vault, isn't an entity (a file that is not inside the included folders, a file under `.knott/` or another hidden folder, a folder, a note without `type`, a file whose frontmatter can't be read), or a `kid:` is malformed or matches no entity or several.

### `knott list [TYPE] [--where KEY=VALUE]... [--fields KEY,...] [--format text|json]`

Lists entities as data. Read-only; it does not validate, and works with the concept and relation files that loaded. The vault is found from the current directory.

```
$ knott list spec --where released_in=0.12.0 --fields status,title
specs/0013-concept-inheritance.md     spec  implemented  0013: Concept inheritance
specs/0014-open-reference-targets.md  spec  implemented  0014: Open reference targets
```

- **Which files.** Every Markdown file whose frontmatter is a mapping with a `type` key, ordered by path. A file whose frontmatter cannot be read is skipped. An entity with invalid values, an unknown type or an abstract type is listed like any other.
- **`TYPE`** keeps the entities whose type is-a `TYPE` (§7); an abstract `TYPE` is allowed. A `TYPE` no concept defines is a usage error that names the known types. An entity of an undefined type appears only without `TYPE`.
- **The record.** `path` (vault-relative, `/`), `type` (as written; a non-string in YAML form, as in `refs`), `kid` (`null` when absent or invalid) and `properties`: frontmatter values as written, converted to JSON. Nothing is coerced to the declared type. A date is `"2026-11-23"`, a datetime its ISO 8601 form with the offset when one was written. A reference or file value stays the text in the file. A null or `""` value is `null`, at any depth. `.nan`, `.inf`, `-.inf`, a binary value and a set are strings in their YAML form, and a nested mapping key that is not a string becomes its YAML text. A top-level key that is not a string can never name a property and is left out.
- **`--where KEY=VALUE`**, repeatable; an entity must pass every one. It needs `TYPE`, and `KEY` must be a top-level property of `TYPE`, own or inherited. The text is split at the first `=`. `VALUE` is read by the declared shape: `string` and `file` the text as is; `integer` `-?[0-9]+`; `number` an integer or a decimal (`-?[0-9]+(\.[0-9]+)?`); `boolean` `true` or `false`; `date` `YYYY-MM-DD`; `datetime` ISO 8601 with a time; `enum` one of the options, exact case; `reference` an entity as a path relative to the current directory or `kid:<uuid>`; a `list` of one of these as for its items, and any item may match. `object`, `map`, a list of them and a list of lists cannot be filtered by a value. A `VALUE` that cannot be read is a usage error that says what was expected.
- **Matching.** A value matches only when it has the declared kind (§8) and equals `VALUE`: an integer is not `3.0` or `"3"`; a number is an integer or float equal to it; a date or datetime may be written quoted in ISO form; a datetime with an offset equals the same moment written with another offset, and never one without an offset. A reference matches when it resolves (§11) to that entity, whatever form the file uses; one that does not resolve matches nothing, and the target-type check is not applied. An empty `VALUE` keeps the entities where the property is absent (§8, decision 0005): missing, `null`, `""`, and an empty container of the declared kind; it is allowed for every shape.
- **`--fields a,b,c`** adds top-level frontmatter keys, declared or not, in that order; names are trimmed. Without it the output has `path`, `type` and `kid`, and JSON has no `properties` key. `type`, `kid` and `path`, an empty name and a repeated name are usage errors.
- **Text.** One line per entity: path, type, then each field. Every column but the last is padded to its widest value plus two spaces; no line ends in spaces. A string is printed as is with line breaks replaced by a space; a number, boolean, date or datetime in its JSON form without quotes; a list or mapping as JSON on one line with `, ` and `: ` separators; `null` as `-`. No match prints `no entities`.
- **`--format json`** prints `{"entities": [{path, type, kid, properties}]}`; no match is `{"entities": []}`.
- **Exit codes.** `0` on success, including no match. `1` for the legacy layout (`schema-legacy-layout` on stderr), checked first. `2` for no vault, an unknown `TYPE`, `--where` without `TYPE`, a `KEY` that is not a property of `TYPE`, a missing `=`, a shape that cannot be filtered, a `VALUE` that cannot be read, or a bad `--fields` name.

### `knott show PATH [--body] [--format text|json]`

Prints one entity: the record above with every frontmatter key but `type` and `kid`, in file order; its outgoing references, resolved; and its incoming links. `PATH` and the exit codes are those of `refs`. Read-only; it does not validate.

```
$ knott show specs/0006-relation-definitions.md
specs/0006-relation-definitions.md  spec

properties
  title        0006: Relation definitions and reverse lookup
  status       implemented
  created_on   2026-11-23
  released_in  0.6.0

references
  realizes[0]   intents/relation-definitions.md                           intent
  decisions[0]  decisions/0010-concept-files-and-reference-properties.md  decision
  decisions[1]  decisions/0003-source-side-relations.md                   decision
  concepts[0]   concepts/relation.md                                      concept
  concepts[1]   concepts/ontology.md                                      concept
  concepts[2]   concepts/schema.md                                        concept
  amends[0]     specs/0005-concept-files.md                               spec      (amends)

referenced by
  amended_by
    specs/0007-view-inline-relations.md   spec  amends[0]
    specs/0013-concept-inheritance.md     spec  amends[1]
    specs/0014-open-reference-targets.md  spec  amends[1]
```

- **`references`**: every value of a declared reference property, own or inherited, at any depth, in schema order (list items in list order, map values in file order). Each has `field` (`realizes[0]`, `speakers[1].person`, `roles.lead`), `relation` (the relation the property names, or `null`), `value` (as written), the target's `path`, `type` and `kid`, and `error`: `null`, or the code `validate` reports for that value. A value that resolves to an entity of an accepted type has no error. An entity of another type: its path, type and `kid`, `relation-target-type-mismatch`. A Markdown file that is not an entity: its path, `relation-target-not-entity`. No file, or a `kid` no entity has: `relation-target-not-found`. A path that leaves the vault: `relation-target-outside-vault`. A `kid` several entities claim: `relation-target-ambiguous`. Not a reference (a wikilink, a URL, a malformed `kid`, a non-string): `relation-invalid-value`. In the last four, `path`, `type` and `kid` are `null`. A value of the wrong kind for the property (one value where a list is declared, a list where one is, a map key that is not a string) is one row at the property's path, with the value as written and `relation-invalid-value`; so is an empty list item or map value, with value `null`. An absent property gives no row, required or not. An entity whose type no concept defines has no declared references and so no rows.
- **`referenced_by`**: the groups of `refs` for this entity, unchanged.
- **Text.** The header is the path, two spaces and the type, then two spaces and `kid:<uuid>` when the entity has a `kid`. `properties` lists every top-level key except those declared as a reference or a list of references, as `name  value`, values printed as in `list`. `references` lists field, target path, target type, then the relation in parentheses, in columns; a row with no path shows the value as written and the error code where the type would be; a row with a path and no type shows the error code there; a row with a type and an error ends with the error code. `referenced by` holds the output of `refs` from its first group on, indented by two spaces. Sections are separated by a blank line, each under its name; a section with nothing in it is left out. `--body` adds a `body` section last: the name, then the body verbatim from the line after the closing `---`, not indented; a blank body has no section.
- **`--format json`** prints `{"entity": {path, type, kid, properties}, "references": [{field, relation, value, path, type, kid, error}], "referenced_by": [RefGroup]}`, and `"body"` only with `--body` (`null` when blank). `properties` holds every key, references included.

### `knott export [TYPE]... [--body]`

Prints the vault as one JSON document, for an application that keeps a copy of it. Read-only. The vault is found from the current directory. Each Markdown file is read and parsed once, and validation, resolution, the fingerprint and the body share that read.

- **Which entities.** Those of `list`, ordered by path. With types, the entities whose type is-a one of them (§7), each once. A `TYPE` no concept defines is a usage error that names the known types.
- **The document** is `{"format": 1, "types", "bodies", "validation", "entities"}`. `format` is the version of the format: it changes when a key is removed or changes its meaning, not when one is added. `types` is the types asked for, sorted, or `null` for the whole vault; `bodies` is whether `--body` was given. `validation` is `{ok, stats, issues}` as from `validate --format json`, always for the whole vault. The document has no timestamp and no absolute path: the same vault gives the same bytes.
- **An entity** is `{path, type, kid, fingerprint, properties, references, files, body}`, every key always present. The record and `references` are those of `show`. `body` is the body verbatim with `--body`, `null` when blank or not asked for. A file whose frontmatter cannot be read is not an entity; it is in `validation` as `entity-invalid-frontmatter`.
- **`files`**: every value of a declared file property, at any depth, in schema order: `field`, `value` (as written), `path`, `connector`, `error`. A file in the vault has its vault-relative `path`; one whose extension `accept` does not list keeps it, with `file-extension-mismatch`. A URI of a declared connector has `connector` and no `path`. Any other value has neither, and the `file-*` code `validate` reports. Malformed values give rows as in `references`, with `file-invalid-value`.
- **`fingerprint`** is `sha256:` and the hexadecimal SHA-256 of the entity's own file, frontmatter and body, as UTF-8 text with `\r\n` read as `\n` and without a byte order mark. It covers the body also without `--body`. It does not cover the path, the resolved targets in `references` and `files`, or the content of the files named there.
- **Exit codes.** `0` when the vault is valid. `1` when it has issues; the document is still printed in full. With the legacy layout it has the `schema-legacy-layout` issue and no entities, whatever types are given. `2` for no vault or an unknown `TYPE`, with nothing on stdout.

### `knott mv SOURCE DEST [--dry-run] [--format text|json]`

Moves or renames one Markdown file and rewrites every link the move would break (decision 0013). The second command that edits user files, after `validate --fix`. The vault is found from `SOURCE`, or from the current directory for `kid:`.

```
$ knott mv specs/0006-relation-definitions.md specs/0006-relations.md
moved specs/0006-relation-definitions.md → specs/0006-relations.md

updated 7 links in 6 files
  README.md:72                             body
  concepts/relation.md:123                 body
  intents/relation-definitions.md:26       body
  specs/0007-view-inline-relations.md:13   amends[0]
  specs/0013-concept-inheritance.md:20     amends[1]
  specs/0013-concept-inheritance.md:111    body
  specs/0014-open-reference-targets.md:19  amends[1]
```

- **`SOURCE`** is a Markdown file discovery sees, an entity or a plain note: a path relative to the current directory, or `kid:<uuid>`. A file whose frontmatter cannot be read, and a symbolic link, are refused. So is a `DEST` that is not inside the included folders (§3): the file would stop being an entity.
- **`DEST`** is the new path, relative to the current directory; an existing directory keeps the file's name. It must end in `.md`, be inside the vault, have no folder whose name starts with `.` and no `#` in its path, not sit under a file, and not exist. Missing folders are created; nothing is overwritten. Symbolic links in the existing folders of `DEST` are resolved first, and a path that then leaves the vault is refused. A rename that changes only letter case is allowed, also on a file system that ignores case.
- **Searched**: every Markdown file discovery sees, and the bodies of the files under `.knott/relations/`, `.knott/connectors/` and `.knott/loops/`. Not concept files (a template's links are relative to the entity that copies it), and not other hidden folders. A file whose frontmatter cannot be read, and a Markdown file that is a symbolic link, are not searched and are reported as `skipped`, whether or not they link to `SOURCE`. The example above is the docs vault before specs 0016 to 0019 were added.
- **Frontmatter.** In an entity whose type a concept defines, a string value at a declared `reference` or `file` property, own or inherited, at any depth, is rewritten when the path it names (a plain path or a Markdown link, §11 and §8) resolves to `SOURCE`, with exact case. A `kid:` reference and a URI are never changed. The target-type check is not applied. Undeclared keys, and the frontmatter of plain notes, of entities of an undefined type and of files under `.knott/`, are not touched.
- **Bodies.** An inline link `[text](dest)` or image `![alt](dest)` is rewritten when `dest` is a relative path (not a URL, not absolute, not only a fragment) that resolves to `SOURCE`, with exact case. `dest` is read up to an unescaped closing `)` with parentheses balanced, or between `<` and `>`; it may be percent-encoded; a `#fragment` and a title (`"…"`, `'…'` or `(…)`) are kept as written. Text inside a fenced code block (a line of three or more `` ` `` or `~`, indented by at most three spaces, to a closing fence of the same character and at least that length, or to the end) and inside an inline code span (a run of backticks to the next run of the same length before a blank line) is skipped. Indented code blocks, fences indented by more than three spaces or inside a blockquote, and HTML comments are not recognised: a link in one is rewritten. Wikilinks, reference-style definitions, HTML attributes, autolinks and bare paths are not rewritten.
- **The moved file's own links.** When its folder changes, every path value at its declared `reference` and `file` properties and every relative inline link and image in its body is rewritten to name the same file from the new place; a link to itself follows the move. One that names no existing file in the vault (with exact case; a folder is not a file) is left as written and reported as `unchanged`, with the reason. When only the name changes, only its links to itself are rewritten.
- **The new destination** is the shortest relative path from the linking file's folder to the target, with `/` and no leading `./`, except that `./` is put in front when its first segment contains `:` (it would read as a URI) or, for a plain frontmatter path, when it starts with `[`. In a Markdown link in frontmatter, `<…>` is kept and `%`, `<`, `>` are percent-encoded; without `<…>`, space, `%`, `(`, `)`, `<` and `>` are. A body link is encoded the same way, and `#` too. The label, the title, the fragment and the spaces around a frontmatter value are copied unchanged.
- **YAML.** A value keeps its quoting: inside `"…"`, `"` and `\` are escaped; inside `'…'`, `'` is doubled. A plain value stays plain when the file then still reads as the same frontmatter with that value replaced, and is written in double quotes otherwise. A block scalar, a scalar that spans several lines, and a value reached through an alias or a merge key cannot be edited in place: the move is refused, naming the file and field. Every other byte of every file stays the same.
- **Checks before writing.** All edits are prepared in memory. Each edited file is parsed again: its frontmatter must equal the old one, value for value and kind for kind, with exactly the rewritten values replaced; its body must hold the same number of links; and each rewritten link, read from the file's place after the move, must name the intended target. If any file fails, nothing is written (exit `2`).
- **Writing.** The moved file is created at `DEST` with its own links rewritten and its permission bits; each referring file is replaced atomically, in path order; `SOURCE` is removed last. An I/O error stops the command and names the files already written. A case-only rename on a file system that ignores case renames the file in place after the referring files are written. An emptied folder is left in place. Git is not called.
- **After the move.** No validation, except: when the moved entity's type declares `path` or `filename` and `DEST` does not fit, the move is done and `entity-misplaced` or `entity-invalid-name` is printed to stderr in the format of §20, as a warning.
- **`--dry-run`** does everything up to and including the checks, prints the same output with `would move` and `would update`, and writes nothing.
- **Text.** `moved <old> → <new>`, vault-relative. After a blank line, `updated N links in M files` (singular for one), then one line per rewritten link, indented by two spaces: `path:line`, padded to the widest plus two spaces, then the property path, or `body`; ordered by path, then line; the moved file's own links under its new path. With none: `no links to update`. Then, when they have entries, `unchanged N links` and `skipped N files` blocks, each line ending with the reason.
- **`--format json`** prints `{"from", "to", "kid", "dry_run", "updated": [{path, line, field, old, new}], "unchanged": [{path, line, field, value, reason}], "skipped": [{path, reason}], "issues": [Issue]}`. `field` is `null` for a body link. For a frontmatter value `old` and `new` are the whole value; for a body link, the destination with its fragment.
- **Exit codes.** `0` when the file was moved, or would be, with or without warnings. `1` for the legacy layout. `2` for no vault, a bad `SOURCE` or `DEST`, a link that cannot be edited in place, a failed check, or an I/O error.

---

## 15. Authoring

Knott does not own entity authoring in v0. An agent or human creates a Markdown file directly and runs:

```sh
knott validate path/to/file.md
```

Not in v0: `knott create`, `knott edit`, `knott link`.

---

## 16. Agent skill

Ship an agent instruction document in the repo at `src/knott/_skills/knott/SKILL.md`, in Agent Skills format (frontmatter with `name` and `description`). It explains:

- what a Knott vault is, and that Markdown is the source of truth
- where concept files live, how to read them, and how to use the body template
- how to discover types (`knott types --tree`, `knott types NAME`)
- how to create an entity and write references (relative paths, Markdown-link form, quoted; strict cardinality; nested references)
- that `knott validate <file>` must be run after every change
- open references: `→ any` accepts any entity, which must still exist in the vault
- inheritance: an entity's type is concrete and the most specific that fits, inherited properties and settings count as the type's own, and `extends` is for a real "is a"
- relation files: how to read their guidance, never to write an inverse, and `relation-cycle`
- moving: `knott mv` to rename or move a file, never `mv` or `git mv`; `knott refs` before deleting or replacing
- reading entities: `knott list` to find entities by type and property value, and `knott show` for one entity's properties and links without its body, instead of `grep` and whole-file reads; `knott export` only for programs that copy the vault

Typical agent workflow:

1. Run `knott types --tree` for the overview, and `knott types --verbose` to choose between types.
2. Run `knott types NAME` for the type to write: its properties, template, and the relations and loops it uses.
3. Create or update the Markdown entity, in a folder the type's `path` allows and under a name its `filename` allows, when it declares them, starting a new body from the concept's template.
4. Write references as relative paths, one value for a `reference` and a list for a `list` of references.
5. Run `knott validate <file>`.
6. Fix every reported issue before finishing.

The skill describes usage. The CLI provides deterministic behavior.

---

## 17. Indexing and search

Out of scope for v0. No SQLite, FTS, vector DBs, embeddings, graph DBs, RDF stores, persistent or background indexes.

The reference index behind cycles and reverse lookup (§9, §10) lives in memory for one run and is never written.

Any future index must be derived, disposable, and fully rebuildable from the files:

```
Markdown files → rebuildable derived index → search / traversal / retrieval
```

---

## 18. Semantic model

Knott borrows vocabulary from RDF (entity, attribute, relation/predicate, schema) but does not implement RDF. Relation definitions (§9) name a link's inverse and mark it symmetric or acyclic; inverses are labels for reverse lookup, never stored or inferred. Not in v0: RDF serialization, RDFS, OWL, SPARQL, reasoning, inference, transitive relations (`transitive` is reserved), domain and range on relations, cardinality constraints beyond `required` and `reference` vs `list`.

The model must stay small enough to understand by reading a few concept files.

---

## 19. Versioning

- Knott follows SemVer (`0.1.0`, `0.2.0`, …).
- The vault records `knott_version` at init (§3).
- Schemas have no version field; Git holds their history.
- If the storage format ever needs independent versioning, add `format_version` then. Do not conflate package and format versions.

---

## 20. Output and errors

Errors must be useful to humans and agents: deterministic, readable, actionable.

Every issue has:

| Field | Meaning |
|---|---|
| `code` | stable kebab-case identifier (list below) |
| `path` | vault-relative path of the file with the problem |
| `line` | 1-based line in that file, when known |
| `field` | frontmatter or schema key, when applicable |
| `message` | human-readable explanation, including expected vs actual |

Line numbers come from PyYAML's `compose()` node marks. If a line can't be determined, omit it rather than guess.

Text output format:

```
✗ transcripts/foo.md:4  derived_from
  relation `derived_from` expects target type `script`
  but `../scripts/foo.md` has type `feedback`

1 validation error
```

Issues are sorted by path, then line.

Success output:

```
✓ 2 schemas
✓ 2 entities
✓ 1 relation
✓ vault is valid
```

"Relations" counts each resolved reference, so a list of three counts as 3. File values are checked but not counted.

### Issue codes

```
schema-invalid-yaml        schema-invalid-field       schema-duplicate-type
schema-unknown-target      schema-legacy-layout       schema-duplicate-relation
schema-duplicate-connector schema-unknown-parent      schema-extends-cycle
schema-property-redefined
relation-unknown           relation-inverse-conflict  relation-symmetric-mismatch
entity-invalid-frontmatter entity-unknown-type        not-an-entity
entity-misplaced           entity-invalid-name        entity-abstract-type
kid-missing                kid-invalid                kid-duplicate
attribute-missing          attribute-type-mismatch    attribute-unknown-field
attribute-unknown-option
relation-missing           relation-invalid-value     relation-target-outside-vault
relation-target-not-found  relation-target-not-entity relation-target-type-mismatch
relation-target-ambiguous  relation-cycle
file-missing               file-invalid-value         file-unknown-connector
file-outside-vault         file-not-found             file-extension-mismatch
schema-duplicate-loop      loop-invalid-target        loop-stage-unmet
```

### Exit codes

| Code | Meaning |
|---|---|
| `0` | success / valid |
| `1` | one or more validation issues (schema or entity) |
| `2` | usage error, no vault found, unreadable or malformed `.knott/config.yaml`, an invalid `include` in it, or a path argument that doesn't exist |

---

## 21. Python API

Core behavior is available independently of the CLI, and the CLI is a thin adapter over it:

```python
from knott import Knott

vault = Knott.open(".")            # walks up to the vault root; raises VaultNotFoundError, ConfigError
vault.included_folders             # ("docs", "notes/projects"); (".",) when `include` is not set; §3
result = vault.validate()          # or vault.validate(["transcripts/foo.md"])
result.ok                          # bool
result.issues                      # list[Issue], sorted
result.stats                       # schemas / entities / relations counts
vault.validate(fix=True)           # add missing kids first; result.fixed lists them
types = vault.types()              # list[str], sorted
ontology = vault.ontology()        # Ontology: types with properties, templates, counts, relations
ontology.types[0].references()     # [("speakers[].person", OntologyAttribute), …]
ontology.relations                 # [RelationDefinition(name, description, inverse, symmetric,
                                   #   acyclic, guidance, path), …], sorted by name
ontology.connectors                # [ConnectorDefinition(name, description, guidance, path), …]
refs = vault.refs("concepts/kid.md")   # or "kid:<uuid>"; Refs(entity, groups), see §10
vault.entities("spec", where={"status": "draft"}, fields=["title"])  # list[EntityRecord]; §14
vault.show("concepts/kid.md", body=True)  # EntityDetail(entity, references, referenced_by, body)
vault.export(["spec"], body=True)  # VaultExport(format, types, bodies, validation, entities); §14
vault.move("specs/a.md", "archive/a.md", dry_run=True)  # MoveResult; writes unless dry_run; §14
ontology.loops                     # [LoopDefinition(name, description, type, property, stages,
                                   #   exits, guidance, path), …], sorted by name
vault.loops()                      # list[LoopReport], sorted by loop name; see §27
vault.loops("episode-production")  # one LoopReport; KnottError when no loop has that name
vault.migrate()                    # MigrateResult(written, removed, list_fields); see §14
```

`OntologyType.extends`, `abstract`, `ancestors` (nearest first) and `subtypes` (direct children, sorted) describe the hierarchy (§7). `properties`, `template`, `entity_paths`, `filename` and `kid_required` are the effective values; `OntologyAttribute.inherited_from` names the ancestor that declares an inherited top-level property, and `OntologyType.inherited` maps `template`, `path`, `filename` and `kid` to the ancestor each comes from, when it is inherited. `count` is the type's own entities. `OntologyType.entity_paths` lists the folder patterns of the concept's `path` (`[]` when not declared; `OntologyType.path` is the concept file). `OntologyType.filename` is `FilenamePattern(pattern, parts)` or `None`; each part is `FilenamePart(name, match, description)`, in the pattern's order. `OntologyAttribute.open` marks a reference declared `target: any`, whose `targets` is `[]` (§7). `OntologyAttribute.relation` is the relation a reference names (`None` when none, or one no relation file defines). `OntologyAttribute.type` may be `file`; `accept` lists its extensions (`[]` when not declared). It may be `enum`; `options` is then a list of `EnumOption(value, description)`. `Refs` has `entity: EntityRef(path, type, kid)` and `groups: list[RefGroup(label, kind, relation, references: list[Ref(path, type, kid, field, line, direction)])]`; `type` is the frontmatter `type` as written. A relative path passed to `refs()` is resolved against the vault root, as in `validate()`.

`LoopDefinition.stages` and `.exits` are `list[LoopStage(name, needs, guidance)]`. `LoopNeed(kind, property, inverse, relation, type, since)`: `kind` is `property` or `inverse`, `since` is the stage that declares it, and an inverse need with several types is one `LoopNeed` per type. `LoopReport(loop, stages, exits, unplaced)`: `stages` and `exits` are `list[LoopPlacement(stage, entities)]`, empty ones included; `unplaced` and `entities` are `list[LoopEntity(path, kid, title, type, unmet, next, missing_next)]` in path order. `title` is the entity's `title` when its type declares a top-level `string` property of that name and the value is a non-blank string, else the file name. `loops()` does not validate.

`entities(type=None, *, where=None, fields=None)` and `show(path_or_kid, *, body=False)` are `knott list` and `knott show` (§14). `EntityRecord(path, type, kid, properties)`: `properties` is `None` from `entities()` without `fields`; values are Python values as YAML read them (`datetime.date`, not text), with the conversions of §14, and `model_dump(mode="json")` gives the JSON forms. `where` is a mapping, or a sequence of `(key, value)` pairs when one key is given twice; values are typed, not text: an `int` for an integer, an `int` or `float` for a number, a `bool`, a `datetime.date`, a `datetime.datetime`, a `str` for a string, enum option or file, an entity path (resolved against the vault root) or `kid:<uuid>` for a reference, and `None` (or `""`) for "absent". A value of another kind raises `KnottError`, as do the other exit-`2` cases of `knott list`. `EntityDetail(entity, references, referenced_by, body)` holds `OutgoingRef(field, relation, value, path, type, kid, error)` and `RefGroup`s; `show()` raises as `refs()` does.

`export(types=None, *, body=False)` is `knott export` (§14); `types` is one type name or a sequence of them. `VaultExport(format, types, bodies, validation, entities)` holds a `ValidationResult` and `ExportedEntity(path, type, kid, fingerprint, properties, references, files, body)`, with `OutgoingRef`s and `FileValue(field, value, path, connector, error)`s. `model_dump(mode="json")` is the document. It raises `KnottError` for a type no concept defines, and never for validation problems.

`move(source, dest, *, dry_run=False)` is `knott mv` (§14). Relative paths are resolved against the vault root; `source` may be `kid:<uuid>`. `MoveResult(from_, to, kid, dry_run, updated, unchanged, skipped, issues)`, with `UpdatedLink(path, line, field, old, new)`, `UnchangedLink(path, line, field, value, reason)`, `SkippedFile(path, reason)` and `Issue`; `from_` is `from` in `model_dump(mode="json", by_alias=True)`. It raises `PathNotFoundError`, `PathOutsideVaultError` or `KnottError` before anything is written, and `MoveError`, whose `written` lists the files already written, for an I/O error after the first write.

`validate()` returns validation problems as data and never raises for them. It raises only for `2`-class conditions (`KnottError` subclasses in `errors.py`).

---

## 22. Testing

Write behavior and contract tests, not tests of implementation details. Each fixture vault describes external behavior:

```
tests/fixtures/
├── valid-vault/                    # includes plain Markdown notes that must be ignored
├── unknown-type/
├── missing-required-field/
├── wrong-attribute-type/           # incl. bool-as-int, datetime-as-date, unquoted `no`
├── invalid-frontmatter/
├── missing-relation-target/
├── wrong-relation-target-type/
├── relation-outside-vault/
├── relation-markdown-link/         # Markdown-link, <…>, and %20 forms
├── relation-list/
├── unknown-relation-target-type/   # schema references a type that doesn't exist
├── nested-references/              # references inside lists, maps and objects
├── union-target/                   # target: [a, b], partly or wholly unknown
├── reference-cardinality/          # reference vs list of reference
├── legacy-layout/                  # .knott/schemas/ for knott migrate
├── duplicate-schema-type/
├── schema-unknown-key/
├── relation-definitions/           # .knott/relations/ and relation: on references
├── relation-cycles/                # acyclic relations: self-loop, pairs, chains, kid edges
├── relation-refs/                  # knott refs: every group kind and direction
└── loops/                          # a loop with entities at every stage, a side exit and no stage
```

At minimum, test: schema discovery and parsing, entity detection, attribute typing, relation parsing and resolution, target type checks, duplicate schema handling, the CLI output format, and exit codes.

---

## 23. Explicitly out of scope

Do not add, unless needed purely to meet the requirements above:

database as source of truth · search indexes · semantic or vector search · embeddings · automatic inverse relations · global relation registry · RDF / OWL · inference or reasoning · several parents for one concept, schema composition or versioning · migration framework (`knott migrate` is a one-off converter for decision 0010) · UI (an interactive or served app; the static page `knott view` writes is not one) · HTTP server · daemon · filesystem watcher · automatic knowledge extraction · automatic memory selection · agent deciding autonomously what to persist · plugin architecture · wikilink resolution.

Avoid speculative abstractions. Prefer the smallest implementation that satisfies the contract.

---

## 24. Definition of Done

Given `.knott/concepts/script.md`:

```markdown
---
name: script
properties:
  title:
    type: string
    required: true
---
```

and `.knott/concepts/transcript.md`:

```markdown
---
name: transcript
properties:
  title:
    type: string
  derived_from:
    type: reference
    target: script
    description: >
      The script from which this transcript was produced.
---
```

and `scripts/foo.md`:

```markdown
---
type: script
title: Episode 42
---
# Episode 42
```

and `transcripts/foo.md`:

```markdown
---
type: transcript
title: Episode 42 transcript
derived_from: "[Episode 42](../scripts/foo.md)"
---
# Transcript
```

then `knott validate` exits `0` and prints:

```
✓ 2 schemas
✓ 2 entities
✓ 1 relation
✓ vault is valid
```

The same holds when `derived_from` is the plain path `../scripts/foo.md`.

If `scripts/foo.md` changes to `type: feedback` (with a `feedback` schema present), `knott validate` exits `1` and prints:

```
✗ transcripts/foo.md:4  derived_from
  relation `derived_from` expects target type `script`
  but `../scripts/foo.md` has type `feedback`

1 validation error
```

Also: `uvx knott version` works from a built wheel, and `src/knott/_skills/knott/SKILL.md` exists.

---

## 25. Core design principle

When a choice is ambiguous, keep this invariant:

> The files should remain obvious to a human, while Knott adds machine-verifiable semantics on top.

The whole useful v0 path is:

```
discover concept files → parse Markdown + frontmatter → validate attributes → resolve and validate references
```

Do not build beyond it unless this spec requires it.

---

## 26. Proposed additions (not required for v0; accept or drop)

These are cheap and fit the agent-first goal, but they add scope:

- `knott validate --format json`: emits `{ok, stats, issues[]}` using the issue fields from §20. Agents should not have to parse text output.
- `knott types --verbose`: prints each type's `description`, concept file path, references and properties, so an agent can go straight to the right file.
- `knott skill`: prints the bundled `SKILL.md`, so agents installed through `uvx` can find it without the repo.

---

## 27. Loops

A loop is a repeated process that entities of one type pass through. It follows one `enum` property of the type, whose value is the entity's **stage**, and lists what each stage **needs**. Knott describes and checks a loop; it never changes a stage and never creates a file. Each loop is one Markdown file, discovered from `.knott/loops/**/*.md`:

```markdown
---
name: episode-production
description: From an episode idea to a published episode.
type: episode
property: status
stages:
  idea:
  planned:   { needs: [participants] }
  recorded:  { needs: [recorded_at, materials: transcript] }
  published: { needs: [published_at, links, materials: [summary, topics]] }
---
Tasks and the topic backlog live in GitHub Issues, not here.

## recorded

Export the transcript into the episode folder, then run the review.
```

Keys are closed:

| Key | Required | Value |
|---|---|---|
| `name` | yes | `^[a-z][a-z0-9_-]*$`. Loop names are a namespace of their own. |
| `description` | no | string |
| `type` | yes | the name of one concept |
| `property` | yes | a top-level property of that concept whose shape is `enum` |
| `stages` | yes | a non-empty mapping: stage → empty, or a mapping whose only key is `needs` |

- **Stages.** Each key of `stages` is an option of the enum. The written order is the **path**. An option the loop leaves out is a **side exit**: no needs, no next stage.
- **Needs.** A non-empty list. An item is a string, the name of a top-level property of the type, met when the property is not absent (§8, decision 0005, an empty container of the declared kind included); or a mapping with one key, `<inverse>: <type>` or `<inverse>: [<type>, …]`, where `<inverse>` is the `inverse` of a relation, met when, for each listed type, at least one entity of that type has a reference that names the relation and resolves to this entity (the reference index of §10; the target-type check does not matter).
- **Needs add up.** An entity at a stage must meet the needs of that stage and of every stage before it on the path. A need that a later stage repeats counts once, at its first stage.
- A need checks existence only: never a value, a count above one, or a file's content.
- **Guidance.** The body is stored and never checked. A line `## <name>`, where `<name>` is an option of the enum, starts the guidance of that stage or side exit; the text before the first such line is the loop's own guidance. The body is split by lines only (a heading inside a code fence counts). Each part is kept without the blank lines around it; a blank part is `None`.

### Checks on loop files

Run on every command, after concepts and relations are loaded.

- No frontmatter, or invalid YAML: `schema-invalid-yaml`.
- A missing or invalid `name`: `schema-invalid-field`, and no loop. An unknown key: `schema-invalid-field` with a suggestion; the loop still loads. An invalid `description` is dropped.
- A missing `type`, `property` or `stages` (reported at line 1), a `type` or `property` that is not a string, or a malformed `stages` or `needs` (not a mapping or list, empty, a stage key that is not a string, a stage key other than `needs`, a need that is neither a string nor a one-key mapping of strings): `schema-invalid-field`, and the loop is not loaded.
- `loop-invalid-target`, at the line of the value, and the loop is not loaded: `type` names no concept; `property` is not a top-level `enum` property of the type (a list of enums is not one); a stage is not an option (the message lists the options and suggests one); a property need names no top-level property, or the loop's own `property`; an inverse need names no relation's `inverse`; a type in an inverse need names no concept, or one with no reference property that names the relation and can target the loop's type.
- Two files with one `name` (`field` `name`), or two loaded loops with the same `property` on one `type`, or on a type and its subtype (§7; `field` `property`): `schema-duplicate-loop`, at the second file in path order, which defines no loop.
- Entities are not checked against a loop that is not loaded; `knott loops` and `knott view` leave it out.

### Placement and `loop-stage-unmet`

For each loaded loop, each entity of its type with valid frontmatter is placed by the value of the loop's property: at a stage on the path, at a side exit, or at **no stage** (the value is absent, not a string, or not an option).

- For an entity at a stage on the path, each unmet need of that stage and of every earlier stage is one `loop-stage-unmet` issue: `field` is the loop's property, `line` is that property's line. The message is ``stage `S` of loop `L` needs `prop` `` or ``… needs a `T` in `inv` (`rel` pointing here)``, with `` (needed since `E`)`` added when the need belongs to an earlier stage `E`.
- The unmet needs of the **next** stage on the path are the entity's *missing for next*. They are never issues.
- An entity at a side exit or at no stage has neither.
- In a scoped run (§13) only entities in scope are reported; incoming references are read from the whole vault.

See `docs/specs/0010-loops.md`.
