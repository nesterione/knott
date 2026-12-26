---
type: command
title: knott export
synopsis: knott export [TYPE]... [--body]
writes_files: false
concepts:
  - "[Entity](../concepts/entity.md)"
  - "[File](../concepts/file.md)"
  - "[Reference resolution](../concepts/reference-resolution.md)"
---
# knott export

Prints the whole vault as one JSON document, for an application that keeps a copy of it: a backend, a scheduler, a dashboard. Each entity comes with its properties, its references and files resolved, and a fingerprint of its content. The validation result is in the same document. Each file is read once, so it costs about as much as [`knott validate`](validate.md).

- `knott export` prints every entity, ordered by path.
- `knott export TYPE...` prints the entities of those types and their [subtypes](../concepts/schema.md#inheritance).
- `--body` adds the bodies.

To look at a few entities, use [`knott list`](list.md) and [`knott show`](show.md) instead.

## Output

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

- **`format`** is the version of this format. A new key does not change it; a removed key or a new meaning does.
- **`types`** and **`bodies`** say what was asked for. `types` is `null` for the whole vault.
- **`validation`** is what `knott validate --format json` prints, always for the whole vault, also when only some types are exported.
- **`properties`** and **`references`** are those of [`knott show`](show.md): values as written, and each reference with its target or the issue code.
- **`files`** lists the values of [file](../concepts/file.md) properties: `path` is the file's vault-relative path, `connector` the connector of a URI, `error` the issue code `validate` reports.
- **`body`** is the body verbatim, `null` when blank or without `--body`.

The same vault always gives the same document. There is no timestamp in it.

A file whose frontmatter cannot be read is not in `entities`; it is in `validation.issues` as [`entity-invalid-frontmatter`](../issues/entity-invalid-frontmatter.md). Do not take it for a deleted one.

## Fingerprints

`fingerprint` is the SHA-256 of the entity's own file, frontmatter and body, with line endings normalized. It is the same on every machine and for every version of knott. Keep it, and at the next export process only the entities whose fingerprint changed.

It covers nothing outside the file, so these can change while it stays the same:

- the entity's `path`, when the file is moved or renamed;
- the target's `path`, `type` and `kid` in `references`, and `error`: for example when the target of a `kid:` reference moves;
- the content of a file listed in `files`.

If you store resolved references, compare `references` and `files` as well as the fingerprint.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | the vault is valid |
| `1` | the vault has validation issues; the document is printed in full |
| `2` | no vault, malformed `.knott/config.yaml`, or an unknown `TYPE`; nothing is printed to stdout |
