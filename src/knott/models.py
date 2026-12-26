"""Public result types. All plain data."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Issue(_Frozen):
    """One validation problem."""

    code: str
    path: str
    """Vault-relative POSIX path of the file with the problem."""
    line: int | None = None
    """1-based line number, when known."""
    field: str | None = None
    message: str


class Stats(_Frozen):
    schemas: int = 0
    entities: int = 0
    relations: int = 0


class FixedEntity(_Frozen):
    """An entity that `validate(fix=True)` gave a new `kid`."""

    path: str
    kid: str


class ValidationResult(_Frozen):
    issues: list[Issue]
    stats: Stats
    fixed: list[FixedEntity] = []
    """Entities that got a new `kid` (only with ``fix=True``)."""

    @property
    def ok(self) -> bool:
        return not self.issues


class SchemaInfo(_Frozen):
    """A discovered entity type."""

    type: str
    description: str | None
    path: str
    """Vault-relative path of the schema file."""


class InitResult(_Frozen):
    root: str
    created: bool


class MigrateResult(_Frozen):
    """What `Knott.migrate()` changed."""

    written: list[str]
    """Vault-relative paths of the concept files written, sorted."""
    removed: str
    """The legacy folder that was deleted (``.knott/schemas``)."""
    list_fields: list[str]
    """Relations converted to ``list`` of ``reference``, as ``<type>.<field>``."""


class EnumOption(_Frozen):
    """One allowed value of an `enum` property (spec 0009)."""

    value: str
    description: str | None = None


class FilenamePart(_Frozen):
    """One `{part}` of a concept's file-name pattern (spec 0012)."""

    name: str
    match: str | None = None
    """The regular expression the part must match in full; None for any non-empty text."""
    description: str | None = None
    """How to fill the part, for whoever names the file."""


class FilenamePattern(_Frozen):
    """The pattern a concept's `filename` sets for its entity files (spec 0012)."""

    pattern: str
    """Literal text and `{part}` placeholders, without `.md`."""
    parts: list[FilenamePart] = []
    """In the order the pattern uses them."""


class OntologyAttribute(_Frozen):
    """An attribute declared by a type's schema, or a nested part of one."""

    name: str | None
    """Field name; None for a list's `items` or a map's `values`."""
    type: str
    """A scalar type name, or `list`, `object`, `map`, `reference`, `file` or `enum`."""
    required: bool
    description: str | None
    inherited_from: str | None = None
    """For a top-level property a type inherits: the ancestor that declares it."""
    items: OntologyAttribute | None = None
    """For a `list`: the definition of each item."""
    values: OntologyAttribute | None = None
    """For a `map`: the definition of each value (keys are free strings)."""
    fields: list[OntologyAttribute] = []
    """For an `object`: its declared fields, in schema order."""
    targets: list[str] = []
    """For a `reference`: target types that some concept defines, in schema order."""
    unknown_targets: list[str] = []
    """For a `reference`: target types no concept defines (shown, never enforced)."""
    open: bool = False
    """A reference declared `target: any` (spec 0014): any entity; `targets` is `[]`."""
    relation: str | None = None
    """For a `reference`: the relation it names, when a relation file defines it."""
    accept: list[str] = []
    """For a `file`: the extensions a vault file may have, without the dot. Empty: any."""
    options: list[EnumOption] = []
    """For an `enum`: the allowed values, in the concept's order."""

    @property
    def notation(self) -> str:
        """Compact form of the type, e.g. ``list of object`` or ``list of reference → a | b``."""
        inner = self.items or self.values
        if inner is not None:
            return f"{self.type} of {inner.notation}"
        if self.open:
            return f"{self.type} → any"
        if self.targets:
            return f"{self.type} → {' | '.join(self.targets)}"
        return self.type


class OntologyType(_Frozen):
    """A type in the ontology, with its fields and the number of entities using it."""

    type: str
    description: str | None
    path: str
    """Vault-relative path of the schema file."""
    count: int
    """Markdown files whose frontmatter `type` is this type; subtypes are not counted."""
    extends: str | None = None
    """The parent type (spec 0013); None for a root."""
    abstract: bool = False
    """The concept says `abstract: true`: no entity may have this type."""
    ancestors: list[str] = []
    """The parent, its parent, and so on, nearest first."""
    subtypes: list[str] = []
    """The direct children, sorted."""
    inherited: dict[str, str] = {}
    """Which ancestor each inherited setting comes from, by key: `template`, `path`,
    `filename` or `kid`. A key is absent when the type declares the setting itself or
    has none."""
    kid_required: bool = False
    """The schema, or an ancestor's, says `kid: required`."""
    entity_paths: list[str] = []
    """Folder patterns the concept's `path` allows; `[]` when entities can live anywhere."""
    filename: FilenamePattern | None = None
    """The file-name pattern the concept's `filename` sets; None when any name is fine."""
    properties: list[OntologyAttribute]
    """Top-level properties in schema order; references are properties too."""
    template: str | None = None
    """The concept file's body: a template for entity bodies. None when blank."""

    def references(self) -> list[tuple[str, OntologyAttribute]]:
        """Every reference property at any depth, in schema order, with its path.

        Paths use ``[]`` for a list's items and ``*`` for a map's values, e.g.
        ``derived_from``, ``sources[]``, ``speakers[].person``, ``roles.*``.
        """
        return [(path, node) for path, node, _ in iter_reference_paths(self.properties)]


def iter_reference_paths(
    properties: list[OntologyAttribute],
) -> Iterator[tuple[str, OntologyAttribute, bool]]:
    """Walk references like `OntologyType.references`, also yielding whether each is required.

    A reference is required when every named step on its path is required, so every
    valid entity holds at least one value there.
    """
    for prop in properties:
        yield from _walk_references(prop, prop.name or "", prop.required)


def _walk_references(
    node: OntologyAttribute, path: str, required: bool
) -> Iterator[tuple[str, OntologyAttribute, bool]]:
    if node.type == "reference":
        yield path, node, required
    elif node.items is not None:
        yield from _walk_references(node.items, f"{path}[]", required)
    elif node.values is not None:
        yield from _walk_references(node.values, f"{path}.*", required)
    for field in node.fields:
        yield from _walk_references(field, f"{path}.{field.name}", required and field.required)


class RelationDefinition(_Frozen):
    """A relation file in ``.knott/relations/`` (spec 0006)."""

    name: str
    description: str | None
    inverse: str | None
    """The relation's name read from the target side."""
    symmetric: bool
    acyclic: bool
    guidance: str | None
    """The relation file's body, verbatim; None when blank."""
    path: str
    """Vault-relative path of the relation file."""


class ConnectorDefinition(_Frozen):
    """A connector file in ``.knott/connectors/`` (spec 0008)."""

    name: str
    """The URI scheme of files kept behind this connector, lowercase."""
    description: str | None
    guidance: str | None
    """The connector file's body, verbatim; None when blank."""
    path: str
    """Vault-relative path of the connector file."""


LoopNeedKind = Literal["property", "inverse"]


class LoopNeed(_Frozen):
    """One thing a loop stage needs (spec 0010)."""

    kind: LoopNeedKind
    property: str | None = None
    """For ``property``: the top-level property that must be set."""
    inverse: str | None = None
    """For ``inverse``: the relation's inverse, e.g. ``materials``."""
    relation: str | None = None
    """For ``inverse``: the relation the pointing entity's reference names."""
    type: str | None = None
    """For ``inverse``: the type of the entity that must point here."""
    since: str
    """The stage that declares the need."""


def need_label(need: LoopNeed) -> str:
    """Short form of a need: ``recorded_at``, or ``transcript in materials``."""
    if need.kind == "property":
        return str(need.property)
    return f"{need.type} in {need.inverse}"


def need_text(need: LoopNeed) -> str:
    """A need as the tail of "stage … needs …"."""
    if need.kind == "property":
        return f"`{need.property}`"
    return f"a `{need.type}` in `{need.inverse}` (`{need.relation}` pointing here)"


class LoopStage(_Frozen):
    """A stage of a loop, or a side exit (which never has needs)."""

    name: str
    needs: list[LoopNeed] = []
    guidance: str | None = None
    """The part of the loop file's body under ``## <name>``; None when blank."""


class LoopDefinition(_Frozen):
    """A loop file in ``.knott/loops/`` (spec 0010)."""

    name: str
    description: str | None
    type: str
    property: str
    """The top-level enum property of ``type`` whose value is an entity's stage."""
    stages: list[LoopStage]
    """The path, in the loop's order."""
    exits: list[LoopStage]
    """Options of the enum the loop leaves out, in the enum's order."""
    guidance: str | None
    """The body before the first stage heading; None when blank."""
    path: str
    """Vault-relative path of the loop file."""


class LoopEntity(_Frozen):
    """An entity in a loop."""

    path: str
    kid: str | None
    title: str
    """The entity's `title` when its type has that string property and it is set,
    else the file name."""
    type: str = ""
    """The entity's own type: the loop's type, or a subtype of it (spec 0013)."""
    unmet: list[LoopNeed] = []
    """Needs of its stage, or an earlier one, that are not met: `loop-stage-unmet`."""
    next: str | None = None
    """The following stage on the path; None at the last stage, a side exit or no stage."""
    missing_next: list[LoopNeed] = []
    """Needs of ``next`` that are not met yet. Not issues."""


class LoopPlacement(_Frozen):
    stage: str
    entities: list[LoopEntity]


class LoopReport(_Frozen):
    """Where every entity of a loop's type stands (spec 0010)."""

    loop: LoopDefinition
    stages: list[LoopPlacement]
    """One per stage on the path, in order, empty stages included."""
    exits: list[LoopPlacement]
    unplaced: list[LoopEntity]
    """Entities whose stage property is absent or not an option."""


class Ontology(_Frozen):
    """The vault's types, relations and the references between them."""

    vault: str
    """Directory name of the vault root."""
    types: list[OntologyType]
    schema_issues: int
    relations: list[RelationDefinition] = []
    """Every relation that loaded, sorted by name."""
    connectors: list[ConnectorDefinition] = []
    """Every connector that loaded, sorted by name."""
    loops: list[LoopDefinition] = []
    """Every loop that loaded, sorted by name."""


RefKind = Literal["inverse", "symmetric", "relation", "property"]
RefDirection = Literal["in", "out", "both"]


class EntityRef(_Frozen):
    """The entity whose references `Knott.refs()` lists."""

    path: str
    """Vault-relative POSIX path."""
    type: str
    """The frontmatter `type`, as written."""
    kid: str | None
    """The entity's `kid`, when it has a valid one."""


class Ref(_Frozen):
    """One linked entity in a reverse-lookup group."""

    path: str
    """Vault-relative path of the linked entity."""
    type: str
    """The linked entity's frontmatter `type`."""
    kid: str | None
    """The linked entity's `kid`, when it has a valid one."""
    field: str
    """Where the link is stored, e.g. ``affects[0]``: in the linked entity, or, for
    direction ``out``, in the looked-up entity."""
    line: int | None
    """1-based line of that reference, in the file that stores it."""
    direction: RefDirection
    """``in`` (the linked entity stores it), ``out`` (only the looked-up entity stores
    it) or ``both``. Always ``in`` outside symmetric groups."""


class RefGroup(_Frozen):
    """References that share a label: an inverse name, a relation, or a property."""

    label: str
    """``superseded_by``, ``related``, ``← about`` or ``← guide.concepts[]``."""
    kind: RefKind
    relation: str | None
    """The relation the referring properties name; None for ``property`` groups."""
    references: list[Ref]


class Refs(_Frozen):
    """Every reference in the vault that resolves to one entity (spec 0006)."""

    entity: EntityRef
    groups: list[RefGroup]
    """``inverse``, ``symmetric`` and ``relation`` groups by label, then ``property``
    groups by label."""


def _json_value(value: Any) -> Any:
    """Dates and datetimes in ISO 8601 form, with the offset as written (``+00:00``)."""
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    return value


class EntityRecord(_Frozen):
    """One entity as data (spec 0016)."""

    path: str
    """Vault-relative POSIX path."""
    type: str
    """The frontmatter `type` as written; a non-string in YAML form."""
    kid: str | None
    """The entity's `kid`, when it has a valid one."""
    properties: dict[str, Any] | None = None
    """Frontmatter values as written, by key: all keys but `type` and `kid` from
    `Knott.show()`, the chosen fields from `Knott.entities()`, and None from
    `Knott.entities()` without fields. Dates are `datetime.date`; a blank value is
    None; a value JSON cannot hold is its YAML text."""

    @field_serializer("properties", when_used="json")
    def _properties_json(self, value: dict[str, Any] | None) -> Any:
        return _json_value(value)


class OutgoingRef(_Frozen):
    """One value of a declared reference property of an entity (spec 0016)."""

    field: str
    """Where the value sits: ``realizes[0]``, ``speakers[1].person``."""
    relation: str | None
    """The relation the property names, when a relation file defines it."""
    value: Any
    """The value as written."""
    path: str | None
    """Vault-relative path of the file the value resolves to; None when it resolves to none."""
    type: str | None
    """The target's frontmatter `type`; None when the target is not an entity."""
    kid: str | None
    """The target's `kid`, when it has a valid one."""
    error: str | None
    """The issue code `validate` reports for this value; None when it has none."""

    @field_serializer("value", when_used="json")
    def _value_json(self, value: Any) -> Any:
        return _json_value(value)


class EntityDetail(_Frozen):
    """One entity with its links in both directions (spec 0016)."""

    entity: EntityRecord
    references: list[OutgoingRef]
    """Outgoing references, in schema order."""
    referenced_by: list[RefGroup]
    """The groups of `Knott.refs()` for this entity."""
    body: str | None = None
    """The body, verbatim, when asked for; None when blank or not asked for."""


class FileValue(_Frozen):
    """One value of a declared file property of an entity (spec 0021)."""

    field: str
    """Where the value sits: ``photo``, ``attachments[0]``, ``takes[1].audio``."""
    value: Any
    """The value as written."""
    path: str | None
    """Vault-relative path of the existing file the value names; None for a URI and
    for a value that names no file in the vault."""
    connector: str | None
    """The connector a URI names; None for a path."""
    error: str | None
    """The issue code `validate` reports for this value; None when it has none."""

    @field_serializer("value", when_used="json")
    def _value_json(self, value: Any) -> Any:
        return _json_value(value)


class ExportedEntity(_Frozen):
    """One entity in full, as `Knott.export()` returns it (spec 0021)."""

    path: str
    """Vault-relative POSIX path."""
    type: str
    """The frontmatter `type` as written; a non-string in YAML form."""
    kid: str | None
    """The entity's `kid`, when it has a valid one."""
    fingerprint: str
    """``sha256:<hex>`` of the entity's own file, frontmatter and body. It does not
    cover the path, nor anything read from other files: `references` can change
    while it stays the same."""
    properties: dict[str, Any]
    """Every frontmatter key but `type` and `kid`, as in `EntityRecord`."""
    references: list[OutgoingRef]
    """Outgoing references, in schema order."""
    files: list[FileValue]
    """Values of file properties, in schema order."""
    body: str | None
    """The body, verbatim; None when blank, or when the export has no bodies."""

    @field_serializer("properties", when_used="json")
    def _properties_json(self, value: dict[str, Any]) -> Any:
        return _json_value(value)


class VaultExport(_Frozen):
    """The vault as one document (spec 0021). ``model_dump(mode="json")`` is what
    `knott export` prints."""

    format: int = 1
    """The version of the document's format. A new key does not change it; a removed
    key or a new meaning of an existing one does."""
    types: list[str] | None
    """The types asked for, sorted; None for the whole vault."""
    bodies: bool
    """Whether the entities carry their bodies."""
    validation: ValidationResult
    """The result of validating the whole vault, whatever `types` is."""
    entities: list[ExportedEntity]
    """Ordered by path."""

    @field_serializer("validation", when_used="json")
    def _validation_json(self, value: ValidationResult) -> dict[str, Any]:
        """The shape of `knott validate --format json`."""
        return {
            "ok": value.ok,
            "stats": value.stats.model_dump(),
            "issues": [issue.model_dump() for issue in value.issues],
        }


class UpdatedLink(_Frozen):
    """One link `Knott.move()` rewrote (spec 0018)."""

    path: str
    """Vault-relative path of the file that holds it; the new path for the moved file."""
    line: int | None
    field: str | None
    """The property path of a frontmatter value; None for a link in the body."""
    old: str
    """The whole value for a frontmatter value; the destination for a body link."""
    new: str


class UnchangedLink(_Frozen):
    """A link of the moved file that was left as written, because it names no existing
    file in the vault."""

    path: str
    line: int | None
    field: str | None
    value: str
    reason: str


class SkippedFile(_Frozen):
    """A file that could not be searched for links."""

    path: str
    reason: str


class MoveResult(_Frozen):
    """What `Knott.move()` did, or with ``dry_run`` would do (spec 0018)."""

    from_: str = Field(serialization_alias="from")
    """The old vault-relative path; ``from`` in JSON."""
    to: str
    kid: str | None
    """The moved entity's `kid`, when it has a valid one."""
    dry_run: bool
    updated: list[UpdatedLink]
    """Rewritten links, by path, then line."""
    unchanged: list[UnchangedLink]
    skipped: list[SkippedFile]
    issues: list[Issue]
    """`entity-misplaced` and `entity-invalid-name` for the entity at its new path: warnings."""
