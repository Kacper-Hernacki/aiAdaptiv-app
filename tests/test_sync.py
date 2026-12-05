"""Folder sync: folder levels (no database), scanning (no database) and the
sync itself (needs Postgres; skipped without it)."""

from __future__ import annotations

import io

import pytest
from docx import Document as WordDocument
from sqlalchemy import select
from typer.testing import CliRunner

from aiadaptiv.config import Policy, PolicyError, get_settings
from aiadaptiv.models import Chunk, Document
from aiadaptiv.sync import scan, source_key, sync_folder

LEVELS = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


def policy(**folders: str) -> Policy:
    return Policy.model_validate({"folders": folders})


# ---- folder levels -----------------------------------------------------------


def test_longest_matching_folder_wins():
    p = Policy.model_validate(
        {"folders": {"": "internal", "Finance": "confidential", "Finance/Payroll": "restricted"}}
    )
    assert p.folder_level("readme.md") == LEVELS["internal"]
    assert p.folder_level("Finance/q1.xlsx") == LEVELS["confidential"]
    assert p.folder_level("Finance/Payroll/2026/march.xlsx") == LEVELS["restricted"]
    assert p.folder_level("Other/notes.md") == LEVELS["internal"]


def test_matching_is_by_whole_folder_name_and_case_insensitive():
    p = Policy.model_validate({"folders": {"Public": "public"}})
    assert p.folder_level("public/a.md") == LEVELS["public"]
    assert p.folder_level("PUBLIC\\sub\\a.md") == LEVELS["public"]
    # "PublicArchive" is not inside "Public": no rule, so the highest level.
    assert p.folder_level("PublicArchive/a.md") == LEVELS["restricted"]


def test_no_rule_means_highest_level():
    assert Policy().folder_level("anything/at/all.pdf") == LEVELS["restricted"]
    assert (
        Policy.model_validate({"folders": {"HR": "restricted", "Public": 0}}).folder_level(
            "Sales/deck.pdf"
        )
        == LEVELS["restricted"]
    )


def test_folder_rules_accept_names_ints_and_slashes():
    p = Policy.model_validate({"folders": {"/Finance/": 2, "./Public": "PUBLIC"}})
    assert p.folders == {"finance": 2, "public": 0}


def test_unknown_folder_level_is_rejected():
    with pytest.raises((PolicyError, ValueError)):
        Policy.model_validate({"folders": {"HR": "secret"}})


def test_example_policy_has_folder_rules():
    p = get_settings().policy
    assert p.folder_level("Public/brochure.pdf") == LEVELS["public"]
    assert p.folder_level("HR/contracts/x.docx") == LEVELS["restricted"]
    assert p.folder_level("notes.md") == LEVELS["internal"]


# ---- scanning ----------------------------------------------------------------


def test_scan_skips_hidden_lock_and_unsupported_files(tmp_path):
    (tmp_path / "Finance").mkdir()
    (tmp_path / "Finance" / "q1.xlsx").write_bytes(b"x")
    (tmp_path / "Finance" / "~$q1.xlsx").write_bytes(b"lock")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "notes.md").write_text("hidden")
    (tmp_path / ".secret.md").write_text("hidden")
    (tmp_path / "photo.jpg").write_bytes(b"x")
    (tmp_path / "readme.MD").write_text("hi")
    assert [rel for rel, _ in scan(tmp_path)] == ["Finance/q1.xlsx", "readme.MD"]


def test_source_key_is_absolute_and_posix(tmp_path):
    assert source_key(tmp_path, "a/b.md") == f"{tmp_path.resolve().as_posix()}/a/b.md"


# ---- sync (Postgres) -----------------------------------------------------------


def make_docx(text: str) -> bytes:
    word = WordDocument()
    word.add_paragraph(text)
    out = io.BytesIO()
    word.save(out)
    return out.getvalue()


def synced(db, root) -> dict[str, Document]:
    prefix = source_key(root, "")
    docs = db.scalars(select(Document).where(Document.source_path.startswith(prefix)))
    return {d.source_path[len(prefix) :]: d for d in docs}


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "Public").mkdir()
    (tmp_path / "HR").mkdir()
    (tmp_path / "Public" / "about.md").write_text("Fernhill makes violins in Lodz.")
    (tmp_path / "HR" / "salaries.docx").write_bytes(make_docx("The CEO earns 30000 PLN."))
    (tmp_path / "plan.txt").write_text("We open a shop in Krakow in May.")
    return tmp_path


RULES = {"": "internal", "Public": "public", "HR": "restricted"}


def test_first_sync_adds_every_file_with_its_folder_level(db, tree):
    result = sync_folder(db, tree, policy(**RULES))
    assert sorted(result.added) == ["HR/salaries.docx", "Public/about.md", "plan.txt"]
    docs = synced(db, tree)
    assert docs["Public/about.md"].level == 0
    assert docs["HR/salaries.docx"].level == 3
    assert docs["plan.txt"].level == 1
    for doc in docs.values():
        assert doc.content_sha256 and doc.chunks
        assert {c.level for c in doc.chunks} == {doc.level}


def test_resync_without_changes_touches_nothing(db, tree):
    sync_folder(db, tree, policy(**RULES))
    ids = {k: d.id for k, d in synced(db, tree).items()}
    result = sync_folder(db, tree, policy(**RULES))
    assert sorted(result.unchanged) == sorted(ids)
    assert not (result.added or result.updated or result.removed or result.relabelled)
    assert {k: d.id for k, d in synced(db, tree).items()} == ids


def test_changed_file_is_reingested(db, tree):
    sync_folder(db, tree, policy(**RULES))
    (tree / "plan.txt").write_text("We open a shop in Gdansk in June.")
    result = sync_folder(db, tree, policy(**RULES))
    assert result.updated == ["plan.txt"]
    doc = synced(db, tree)["plan.txt"]
    assert "Gdansk" in doc.chunks[0].text


def test_rule_change_relabels_document_and_chunks_without_reingesting(db, tree):
    sync_folder(db, tree, policy(**RULES))
    before = synced(db, tree)["Public/about.md"]
    doc_id = before.id
    result = sync_folder(db, tree, policy(**{**RULES, "Public": "confidential"}))
    assert result.relabelled == ["Public/about.md"]
    doc = synced(db, tree)["Public/about.md"]
    assert doc.id == doc_id and doc.level == 2
    levels = db.scalars(select(Chunk.level).where(Chunk.document_id == doc_id)).all()
    assert set(levels) == {2}


def test_deleted_file_removes_document(db, tree):
    sync_folder(db, tree, policy(**RULES))
    (tree / "plan.txt").unlink()
    result = sync_folder(db, tree, policy(**RULES))
    assert result.removed == ["plan.txt"]
    assert "plan.txt" not in synced(db, tree)


def test_broken_file_is_reported_and_the_rest_still_syncs(db, tree):
    (tree / "Public" / "broken.docx").write_bytes(b"not a zip")
    result = sync_folder(db, tree, policy(**RULES))
    assert [rel for rel, _ in result.failed] == ["Public/broken.docx"]
    assert sorted(result.added) == ["HR/salaries.docx", "Public/about.md", "plan.txt"]
    assert "Public/broken.docx" not in synced(db, tree)


def test_failed_update_keeps_the_previous_version(db, tree):
    sync_folder(db, tree, policy(**RULES))
    (tree / "HR" / "salaries.docx").write_bytes(b"corrupted")
    result = sync_folder(db, tree, policy(**RULES))
    assert [rel for rel, _ in result.failed] == ["HR/salaries.docx"]
    assert result.updated == []
    assert "30000" in synced(db, tree)["HR/salaries.docx"].chunks[0].text


def test_dry_run_writes_nothing(db, tree):
    result = sync_folder(db, tree, policy(**RULES), dry_run=True)
    assert len(result.added) == 3
    assert synced(db, tree) == {}


def test_other_roots_and_uploads_are_left_alone(db, tree, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    (other / "x.md").write_text("Another share.")
    sync_folder(db, other, policy(**RULES))
    sync_folder(db, tree, policy(**RULES))
    (tree / "plan.txt").unlink()
    sync_folder(db, tree, policy(**RULES))
    assert "x.md" in synced(db, other)


def test_unlisted_folder_gets_highest_level(db, tree):
    (tree / "Board").mkdir()
    (tree / "Board" / "minutes.md").write_text("Board minutes.")
    sync_folder(db, tree, policy(Public="public"))
    assert synced(db, tree)["Board/minutes.md"].level == 3


def test_cli_requires_an_existing_folder(tmp_path):
    from aiadaptiv.cli import app

    result = CliRunner().invoke(app, ["sync", str(tmp_path / "missing")])
    assert result.exit_code != 0
