"""Tests for sandboxed filesystem operations (never touches personal files)."""

import pytest

from desktop_mcp.core import filesystem
from desktop_mcp.utils.validation import ApprovalRequiredError, PermissionDeniedError


def test_filesystem_crud_in_tmp(tmp_path):
    work_dir = tmp_path / "mcp_fs_test"
    created = filesystem.create_directory(str(work_dir))
    assert created["created"] is True
    assert created["exists"] is True

    src_file = work_dir / "hello.txt"
    src_file.write_text("hello desktop mcp", encoding="utf-8")

    listing = filesystem.list_directory(str(work_dir))
    assert listing["count"] == 1
    assert listing["entries"][0]["name"] == "hello.txt"

    content = filesystem.read_file(str(src_file))
    assert content["content"] == "hello desktop mcp"

    copied = work_dir / "hello_copy.txt"
    filesystem.copy_file(str(src_file), str(copied))
    assert copied.exists()

    moved = work_dir / "hello_moved.txt"
    filesystem.move_file(str(copied), str(moved))
    assert moved.exists()
    assert not copied.exists()

    with pytest.raises(ApprovalRequiredError):
        filesystem.delete_file(str(moved), confirm=False)

    deleted = filesystem.delete_file(str(moved), confirm=True)
    assert deleted["deleted"] is True
    assert not moved.exists()


def test_filesystem_blocks_outside_permitted_dirs():
    with pytest.raises(PermissionDeniedError):
        filesystem.read_file(r"C:\Windows\System32\drivers\etc\hosts")
