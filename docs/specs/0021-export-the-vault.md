---
type: spec
title: "0021: Export the vault with content fingerprints"
status: implemented
created_on: 2026-12-26
released_in: "0.16.0"
github_issues: [36]
realizes:
  - "[Read the vault as data](../intents/read-the-vault-as-data.md)"
decisions:
  - "[0001](../decisions/0001-markdown-is-source-of-truth.md)"
  - "[0004](../decisions/0004-strict-typing.md)"
  - "[0009](../decisions/0009-kid-identity.md)"
  - "[0012](../decisions/0012-files-are-property-values.md)"
concepts:
  - "[Entity](../concepts/entity.md)"
  - "[File](../concepts/file.md)"
  - "[Reference resolution](../concepts/reference-resolution.md)"
---
# 0021: Export the vault with content fingerprints

## Summary

`Knott.export()` and `knott export` return a whole vault, or the entities of some types, as one versioned document: every entity with its properties, its outgoing references and file values resolved, a fingerprint of its content, and its body when asked. The document carries the validation result. Everything comes from one read of each file, so an application can load a vault in one call and later sync only what changed. Read-only; nothing breaks.

## Behaviour

### Which entities

- The entities `knott list` would list ([spec 0016](0016-list-and-show-entities.md)), ordered by path: every Markdown file inside the [included folders](0019-included-folders.md) whose frontmatter is a mapping with a `type` key, valid or not.
- With types given, the entities whose type is one of them or a subtype of one, at any depth. An abstract type is allowed. An entity matching several of them appears once. A type no concept defines is a usage error that names the known types.

### The document

| Key | Value |
|---|---|
| `format` | `1`, the version of this format |
| `types` | the types asked for, sorted, without repeats; `null` for the whole vault |
| `bodies` | whether bodies were asked for |
| `validation` | `{ok, stats, issues}`, exactly what `knott validate --format json` prints |
| `entities` | the entities, as below |

`format` changes when a key is removed or an existing key changes its meaning, not when a key is added. `types` and `bodies` make a stored document say what it is: an entity missing from a document with `types: null` is gone, and a `body` of `null` with `bodies: true` is blank.

The same vault gives the same document, byte for byte, on every run and machine. It has no timestamp and no absolute path.

### Validation

`validation` is the result of validating the whole vault, also when only some types are exported: an exported entity may refer to any other. Issues do not stop the export. The consumer refuses the vault when `ok` is `false`, or uses the entities with the issues attached.

A file whose frontmatter cannot be read is not an entity and is not in `entities`. It has an `entity-invalid-frontmatter` issue, so a consumer that syncs an invalid vault can tell a broken file from a deleted one.

### The entity

| Key | Value |
|---|---|
| `path`, `type`, `kid`, `properties` | the record of spec 0016, with every frontmatter key but `type` and `kid`; values as written, converted as defined there |
| `fingerprint` | see below |
| `references` | the outgoing references `knott show` gives, unchanged: `{field, relation, value, path, type, kid, error}` |
| `files` | the file values, below |
| `body` | the body verbatim when bodies were asked for; `null` when blank or not asked for |

Incoming links are not included: they are the outgoing references of the other entities.

### File values

`files` has one row per value of a declared [file property](0008-file-properties.md), at any depth, in schema order: `field`, `value` as written, `path`, `connector` and `error`.

| The value | `path` | `connector` | `error` |
|---|---|---|---|
| names a file in the vault | its vault-relative path | `null` | `null` |
| names a file with an extension `accept` does not list | its vault-relative path | `null` | `file-extension-mismatch` |
| is a URI of a declared connector | `null` | the connector | `null` |
| anything else `validate` reports | `null` | `null` | the `file-*` code |

As for references, a value of the wrong kind (one value where a list is declared, or the reverse, or a map key that is not a string) is one row at the property's path with `file-invalid-value`, an empty list item or map value is a row with `value: null`, and an absent property gives no row. The rows with an error are exactly the `file-*` issues `validate` reports, other than `file-missing`. An entity whose type no concept defines has no rows.

### The fingerprint

`fingerprint` is `sha256:` and the hexadecimal SHA-256 of the entity's own file: all of its text, frontmatter and body, in UTF-8, with `\r\n` read as `\n` and without a byte order mark.

- **It covers the body**, also when the document has no bodies. A consumer that skips bodies may see a change in an entity whose other keys are the same; one that reads bodies never misses a change.
- **It is a hash of the text, not of the parsed values.** Reordering keys or changing a quote changes it. In return it does not depend on the knott version, the schema or a serialization, and anyone can compute it from the file.
- Line endings and the byte order mark are left out because git and editors change them between machines.
- **It covers nothing outside the file.** Three things can change while it stays the same:
  - the `path`: a renamed file keeps its fingerprint, and its `kid`;
  - the resolved half of `references`, `files` and their `error`: a target behind a `kid:` moves, a target changes its type, a file is deleted;
  - the content of a file a property names.

  A consumer that stores resolved references compares them too, or resolves by `kid` itself.

### Cost

Each Markdown file is read and parsed once; validation, resolution, the fingerprint and the body share that read. So the document is also consistent: an entity's fingerprint, properties and body always belong to the same version of its file. The cost is that of `knott validate` plus a small part.

## CLI and API

### `knott export [TYPE]... [--body]`

```
$ knott export
```

```json
{
  "format": 1,
  "types": null,
  "bodies": false,
  "validation": {"ok": true, "stats": {"schemas": 2, "entities": 2, "relations": 1}, "issues": []},
  "entities": [
    {
      "path": "items/one.md",
      "type": "item",
      "kid": null,
      "fingerprint": "sha256:9f2c…",
      "properties": {"title": "One", "owner": "[Ann](../people/ann.md)", "photo": "../files/one.jpg"},
      "references": [
        {"field": "owner", "relation": null, "value": "[Ann](../people/ann.md)",
         "path": "people/ann.md", "type": "person", "kid": null, "error": null}
      ],
      "files": [
        {"field": "photo", "value": "../files/one.jpg", "path": "files/one.jpg",
         "connector": null, "error": null}
      ],
      "body": null
    }
  ]
}
```

- The output is always JSON, so there is no `--format`. Every key is always present.
- The vault is found from the current directory.
- Exit codes: `0` when the vault is valid. `1` when it has issues; the document is printed in full all the same. `2` for no vault or an unknown `TYPE`, with nothing on stdout.

### Python API

- `Knott.export(types: str | Sequence[str] | None = None, *, body: bool = False) -> VaultExport`. Raises `KnottError` for a type no concept defines; validation problems are returned as data.
- `VaultExport(format, types, bodies, validation, entities)`, with `validation: ValidationResult`.
- `ExportedEntity(path, type, kid, fingerprint, properties, references, files, body)`, with `references: list[OutgoingRef]`. Values in `properties` are Python values, as from `show()`.
- `FileValue(field, value, path, connector, error)`.
- `export.model_dump(mode="json")` is the document `knott export` prints.

## Edge cases

| Case | Result |
|---|---|
| `Knott.export([])` | no entities; the whole vault is still validated |
| `knott export item thing`, and `item` extends `thing` | each `item` once |
| The same file with `\r\n` on Windows and `\n` elsewhere | the same fingerprint |
| A blank line added at the end of a body | another fingerprint |
| Two copies of one file | the same fingerprint: it identifies content, not an entity |
| An entity with `type: 42` | in the whole export with type `"42"`; no type argument matches it |
| A `file` value naming a photo that was replaced | the same fingerprint: hash the file at `path` |
| A vault with `.knott/schemas/` | `validation` has the `schema-legacy-layout` issue and `entities` is empty, whatever types are given; exit `1` |
| A vault whose schemas have issues | exported with the concepts that loaded, as `list` and `show` do |

## Out of scope

- A comparison of two exports, or "changed since": the consumer keeps the fingerprints and compares.
- Hashes of the files that properties name. A consumer that ships them hashes them by its own needs.
- Filters by property value: `knott list --where`.
- The ontology in the document: `Knott.ontology()`.
- Making repeated `show()` calls cheaper. Each one reads the whole vault to find incoming links.
- Following chains of links, and filters beyond equality; they stay in the [intent](../intents/read-the-vault-as-data.md).

## Compatibility

Additive. One new command, one new method and three new API models; no existing output changes. Version 0.16.0.
