"""`knott export` and `Knott.export()` (spec 0021)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from knott import ExportedEntity, FileValue, Knott, KnottError, VaultExport
from knott.cli import app
from knott.vault import entity as entity_module

from .conftest import FIXTURES

runner = CliRunner()

K1 = "11111111-1111-4111-8111-111111111111"

THING = "---\nname: thing\nabstract: true\nproperties:\n  title: { type: string }\n---\n"
PERSON = """---
name: person
extends: thing
properties:
  born: { type: date }
  photo: { type: file, accept: [jpg] }
---
"""
ITEM = """---
name: item
extends: thing
properties:
  count: { type: integer }
  owner: { type: reference, relation: owned_by, target: person }
  attachments: { type: list, items: { type: file } }
  takes:
    type: list
    items:
      type: object
      fields: { audio: { type: file }, by: { type: reference, target: person } }
  covers: { type: map, values: { type: file } }
---
"""
ANN = f"""---
type: person
kid: {K1}
title: Ann
born: 1990-05-01
photo: ../files/ann.jpg
---
# Ann

Text.
"""
ONE = f"""---
type: item
title: One
count: 3
owner: "kid:{K1}"
attachments:
  - "[Scan](../files/a%20scan.pdf)"
  - "drive:abc#1"
takes:
  - audio: ../files/ann.jpg
    by: ../people/ann.md
covers:
  front: ../files/ann.jpg
---
"""


def _write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "vault"
    for name, text in {"thing": THING, "person": PERSON, "item": ITEM}.items():
        _write(root, f".knott/concepts/{name}.md", text)
    _write(root, ".knott/relations/owned_by.md", "---\nname: owned_by\n---\n")
    _write(root, ".knott/connectors/drive.md", "---\nname: drive\n---\n")
    _write(root, "people/ann.md", ANN)
    _write(root, "items/one.md", ONE)
    _write(root, "files/ann.jpg", "jpg")
    _write(root, "files/a scan.pdf", "pdf")
    _write(root, "notes/plain.md", "No frontmatter.\n")
    monkeypatch.chdir(root)
    return root


def _entity(export: VaultExport, path: str) -> ExportedEntity:
    return next(e for e in export.entities if e.path == path)


def _fingerprint(root: Path, path: str) -> str:
    return _entity(Knott.open(root).export(), path).fingerprint


# --- the document --------------------------------------------------------------


def test_exports_every_entity_with_its_links_resolved(vault: Path) -> None:
    export = Knott.open(vault).export()
    assert (export.format, export.types, export.bodies) == (1, None, False)
    assert export.validation.ok
    assert export.validation.stats.entities == 2
    assert [e.path for e in export.entities] == ["items/one.md", "people/ann.md"]

    ann = _entity(export, "people/ann.md")
    assert (ann.type, ann.kid, ann.body) == ("person", K1, None)
    assert ann.properties["born"] == dt.date(1990, 5, 1)
    assert "type" not in ann.properties and "kid" not in ann.properties

    one = _entity(export, "items/one.md")
    assert one.properties["count"] == 3
    assert [(r.field, r.relation, r.path, r.type, r.kid, r.error) for r in one.references] == [
        ("owner", "owned_by", "people/ann.md", "person", K1, None),
        ("takes[0].by", None, "people/ann.md", "person", K1, None),
    ]
    assert [(f.field, f.path, f.connector, f.error) for f in one.files] == [
        ("attachments[0]", "files/a scan.pdf", None, None),
        ("attachments[1]", None, "drive", None),
        ("takes[0].audio", "files/ann.jpg", None, None),
        ("covers.front", "files/ann.jpg", None, None),
    ]
    assert one.files[1].value == "drive:abc#1"


def test_body_on_request(vault: Path) -> None:
    export = Knott.open(vault).export(body=True)
    assert export.bodies
    assert _entity(export, "people/ann.md").body == "# Ann\n\nText.\n"
    assert _entity(export, "items/one.md").body is None  # blank


def test_types_include_subtypes(vault: Path) -> None:
    knott = Knott.open(vault)
    assert [e.type for e in knott.export("person").entities] == ["person"]
    assert [e.type for e in knott.export(["thing"]).entities] == ["item", "person"]
    both = knott.export(["person", "item", "person"])
    assert both.types == ["item", "person"]
    assert [e.path for e in both.entities] == ["items/one.md", "people/ann.md"]
    assert knott.export([]).entities == []
    with pytest.raises(KnottError, match=r"no type named `ghost`.*`item`"):
        knott.export(["item", "ghost"])


@pytest.mark.parametrize(
    "name", ["valid-vault", "nested-references", "reference-cardinality", "relation-refs", "loops"]
)
def test_agrees_with_show_and_validate(name: str) -> None:
    knott = Knott.open(FIXTURES / name)
    export = knott.export(body=True)
    assert export.validation == knott.validate()
    assert [e.path for e in export.entities] == [r.path for r in knott.entities()]
    for exported in export.entities:
        detail = knott.show(exported.path, body=True)
        assert exported.references == detail.references
        assert exported.properties == detail.entity.properties
        assert (exported.kid, exported.body) == (detail.entity.kid, detail.body)


def test_reads_each_entity_file_once(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    parsed: list[str] = []
    original = entity_module.parse_markdown

    def counting(text: str, rel_path: str) -> entity_module.MarkdownFile:
        parsed.append(rel_path)
        return original(text, rel_path)

    monkeypatch.setattr(entity_module, "parse_markdown", counting)
    Knott.open(vault).export(body=True)
    scanned = sorted(p for p in parsed if not p.startswith(".knott/"))
    assert scanned == ["items/one.md", "notes/plain.md", "people/ann.md"]


# --- fingerprints --------------------------------------------------------------


def test_fingerprint_is_the_hash_of_the_file(vault: Path) -> None:
    expected = "sha256:" + hashlib.sha256(ANN.encode()).hexdigest()
    assert _fingerprint(vault, "people/ann.md") == expected


@pytest.mark.parametrize(
    "text",
    [
        ANN.replace("title: Ann", "title: Anna"),
        ANN.replace("Text.", "Text!"),
        ANN.replace("title: Ann", "title:  Ann"),
        ANN + "\n",
    ],
    ids=["frontmatter", "body", "yaml-spacing", "trailing-line"],
)
def test_fingerprint_changes_with_the_text(vault: Path, text: str) -> None:
    before = _fingerprint(vault, "people/ann.md")
    other = _fingerprint(vault, "items/one.md")
    _write(vault, "people/ann.md", text)
    assert _fingerprint(vault, "people/ann.md") != before
    assert _fingerprint(vault, "items/one.md") == other


@pytest.mark.parametrize(
    "text", [ANN.replace("\n", "\r\n"), "\ufeff" + ANN], ids=["crlf", "byte-order-mark"]
)
def test_fingerprint_ignores_line_endings_and_bom(vault: Path, text: str) -> None:
    before = _fingerprint(vault, "people/ann.md")
    _write(vault, "people/ann.md", text)
    assert _fingerprint(vault, "people/ann.md") == before


def test_fingerprint_covers_only_the_entity_file(vault: Path) -> None:
    """A target moved behind a `kid`, or a changed photo, leaves it the same."""
    before = Knott.open(vault).export()
    (vault / "people/ann.md").rename(vault / "people/zoe.md")
    _write(vault, "files/ann.jpg", "another picture")
    after = Knott.open(vault).export()
    old, new = _entity(before, "items/one.md"), _entity(after, "items/one.md")
    assert new.fingerprint == old.fingerprint
    assert (old.references[0].path, new.references[0].path) == ("people/ann.md", "people/zoe.md")
    moved = _entity(after, "people/zoe.md")
    assert moved.fingerprint == _entity(before, "people/ann.md").fingerprint


def test_fingerprint_does_not_need_the_body_or_a_filter(vault: Path) -> None:
    knott = Knott.open(vault)
    prints = [
        _entity(e, "people/ann.md").fingerprint
        for e in (knott.export(), knott.export(body=True), knott.export("person"))
    ]
    assert len(set(prints)) == 1


# --- vaults with problems ------------------------------------------------------


def test_file_errors_are_the_codes_validate_reports(vault: Path) -> None:
    _write(
        vault,
        "items/bad.md",
        """---
type: item
attachments:
  - ../files/none.pdf
  - ../../outside.pdf
  - "s3:x"
  - "[[wiki]]"
  - 3
  -
  - ../files
covers: ../files/ann.jpg
---
""",
    )
    _write(vault, "people/bob.md", '---\ntype: person\nphoto: "../files/a scan.pdf"\n---\n')
    _write(vault, "people/cid.md", '---\ntype: person\nphoto: "drive:x"\n---\n')
    export = Knott.open(vault).export()
    bad = _entity(export, "items/bad.md").files
    assert [(f.field, f.error) for f in bad] == [
        ("attachments[0]", "file-not-found"),
        ("attachments[1]", "file-outside-vault"),
        ("attachments[2]", "file-unknown-connector"),
        ("attachments[3]", "file-invalid-value"),
        ("attachments[4]", "file-invalid-value"),
        ("attachments[5]", "file-invalid-value"),
        ("attachments[6]", "file-not-found"),
        ("covers", "file-invalid-value"),
    ]
    assert all(f.path is None and f.connector is None for f in bad)
    assert _entity(export, "people/bob.md").files == [
        FileValue(
            field="photo",
            value="../files/a scan.pdf",
            path="files/a scan.pdf",
            connector=None,
            error="file-extension-mismatch",
        )
    ]
    assert _entity(export, "people/cid.md").files[0].error is None

    assert not export.validation.ok
    issues = {(i.path, i.field, i.code) for i in export.validation.issues}
    rows = {(e.path, f.field, f.error) for e in export.entities for f in e.files if f.error}
    assert rows == issues


def test_unreadable_frontmatter_is_an_issue_not_an_entity(vault: Path) -> None:
    _write(vault, "people/ann.md", "---\ntype: [\n---\n")
    export = Knott.open(vault).export("person")
    assert export.entities == []
    codes = {(i.path, i.code) for i in export.validation.issues}
    assert ("people/ann.md", "entity-invalid-frontmatter") in codes
    # Validation covers the whole vault, not only the exported types.
    assert ("items/one.md", "relation-target-not-found") in codes


def test_unknown_and_non_string_types(vault: Path) -> None:
    _write(vault, "x/ghost.md", "---\ntype: ghost\nphoto: ../files/ann.jpg\n---\n")
    _write(vault, "x/odd.md", "---\ntype: 42\n---\n")
    knott = Knott.open(vault)
    export = knott.export()
    ghost = _entity(export, "x/ghost.md")
    assert (ghost.references, ghost.files) == ([], [])
    assert _entity(export, "x/odd.md").type == "42"
    assert len(knott.export("thing").entities) == 2


def test_legacy_layout_has_its_issue_and_no_entities(tmp_path: Path) -> None:
    root = tmp_path / "legacy"
    shutil.copytree(FIXTURES / "legacy-layout", root)
    for export in (Knott.open(root).export(), Knott.open(root).export("anything")):
        assert [i.code for i in export.validation.issues] == ["schema-legacy-layout"]
        assert export.entities == []


# --- the command ---------------------------------------------------------------


def test_command_prints_the_document(vault: Path) -> None:
    result = runner.invoke(app, ["export"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert list(data) == ["format", "types", "bodies", "validation", "entities"]
    assert data == Knott.open(vault).export().model_dump(mode="json")
    validated = runner.invoke(app, ["validate", "--format", "json"])
    assert data["validation"] == json.loads(validated.stdout)
    ann = data["entities"][1]
    assert list(ann) == [
        "path",
        "type",
        "kid",
        "fingerprint",
        "properties",
        "references",
        "files",
        "body",
    ]
    assert ann["properties"]["born"] == "1990-05-01"
    assert runner.invoke(app, ["export"]).stdout == result.stdout


def test_command_types_and_body(vault: Path) -> None:
    result = runner.invoke(app, ["export", "person", "item", "--body"])
    data = json.loads(result.stdout)
    assert (data["types"], data["bodies"]) == (["item", "person"], True)
    assert data["entities"][1]["body"] == "# Ann\n\nText.\n"


def test_command_exit_codes(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    unknown = runner.invoke(app, ["export", "ghost"])
    assert (unknown.exit_code, unknown.stdout) == (2, "")
    assert "no type named `ghost`" in unknown.stderr

    _write(vault, "people/bob.md", "---\ntype: person\nborn: soon\n---\n")
    invalid = runner.invoke(app, ["export"])
    assert invalid.exit_code == 1
    data = json.loads(invalid.stdout)  # the document is complete all the same
    assert data["validation"]["ok"] is False
    assert len(data["entities"]) == 3

    monkeypatch.chdir(vault.parent)
    assert runner.invoke(app, ["export"]).exit_code == 2
