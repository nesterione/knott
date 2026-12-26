---
type: concept
title: Entity
summary: A Markdown file whose YAML frontmatter is a mapping with a `type` key.
spec_section: "§5–6"
related:
  - "[Frontmatter](frontmatter.md)"
  - "[Schema](schema.md)"
  - "[Attribute](attribute.md)"
  - "[Relation](relation.md)"
---
# Entity

An entity is one knowledge object, stored as one Markdown file:

```markdown
---
type: transcript
title: Episode 42 transcript
derived_from: "[Episode 42 script](../scripts/episode-42.md)"
---
# Episode 42

The body is arbitrary Markdown. Knott does not check it. Three commands touch it: [`knott show --body`](../commands/show.md) and [`knott export --body`](../commands/export.md) print it, and [`knott mv`](../commands/mv.md) rewrites the destinations of the Markdown links in it when a file moves.
```

- **frontmatter** → structured metadata ([attributes](attribute.md) and [relations](relation.md))
- **body** → free text, opaque to Knott. The type's concept file may hold a [template](schema.md) to start from.

## Entity or note?

| File | Treated as |
|---|---|
| no frontmatter | ordinary note, ignored |
| frontmatter without `type` | ordinary note, ignored |
| frontmatter with `type` | **entity**, validated |
| starts with `---` but broken YAML | error: `entity-invalid-frontmatter` |
| any file outside the [included folders](vault.md#included-folders) | never an entity, not read |

This very folder mixes both: `README.md` is a plain note, everything under `concepts/` is an entity.

## One type

Each entity has exactly one `type`, which must be the `name` of a concept file ([schema](schema.md)). There is no multiple typing. A type may [extend](schema.md#inheritance) another, but the entity still names one type, its own, and that type cannot be abstract. Connections to other concepts are expressed through relations.

Where the file is stored is free, unless the type's concept file declares a [`path`](schema.md#where-entities-live). The same holds for the file's name and [`filename`](schema.md#file-names).

Top-level keys the schema does not declare are allowed and never checked, so personal metadata (`tags`, `aliases`, …) can live alongside typed fields.
