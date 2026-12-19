import subprocess
from pathlib import Path

import pytest
from conftest import GitRepo

from flipline.errors import GitError, InputError
from flipline.history import Change, Repository


def test_a_folder_that_is_not_a_repository(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(GitError, match="not a Git repository"):
        Repository(str(plain))
    with pytest.raises(GitError, match="not a Git repository"):
        Repository(str(tmp_path / "missing"))


def test_git_not_on_the_path(
    repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(GitError, match="^git not found$"):
        Repository(str(repo.path))


def test_a_timeout_is_a_git_error(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(command: list[str], **options: object) -> None:
        raise subprocess.TimeoutExpired(command, 2.5)

    monkeypatch.setenv("FLIPLINE_GIT_TIMEOUT", "2.5")
    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(GitError, match=r"^git timed out after 2\.5 s$"):
        Repository(str(repo.path))


@pytest.mark.parametrize("text", ["", "abc", "0", "-1", "nan", "inf"])
def test_a_bad_timeout_setting(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    monkeypatch.setenv("FLIPLINE_GIT_TIMEOUT", text)
    with pytest.raises(InputError, match="FLIPLINE_GIT_TIMEOUT"):
        Repository(str(repo.path))


def test_a_subfolder_opens_the_whole_repository(repo: GitRepo) -> None:
    repo.commit({"pkg/a.py": "x = 1\n"})
    opened = Repository(str(repo.path / "pkg"))
    assert Path(opened.path).resolve() == repo.path.resolve()


def test_revisions(repo: GitRepo) -> None:
    first = repo.commit({"a.py": "x = 1\n"}, date="2017-07-18T16:46:36+06:00")
    repo.git("tag", "v1")
    found = Repository(str(repo.path))
    for name in ("HEAD", "main", "v1", first[:10], first):
        commit = found.commit(name)
        assert (commit.full, commit.date) == (first, "2017-07-18")
        assert len(commit.short) >= 9 and first.startswith(commit.short)
    for name in ("nosuchrev", "HEAD~5", "--all", first[:10] + ":a.py"):
        with pytest.raises(GitError, match="unknown revision"):
            found.commit(name)


def test_first_parent(repo: GitRepo, tmp_path: Path) -> None:
    first = repo.commit({"a.py": "x = 1\n"})
    second = repo.commit({"a.py": "x = 2\n"})
    found = Repository(str(repo.path))
    assert found.first_parent(found.commit(first)) is None
    parent = found.first_parent(found.commit(second))
    assert parent is not None and parent.full == first

    shallow = tmp_path / "shallow"
    repo.git("clone", "--quiet", "--depth=1", repo.path.as_uri(), str(shallow))
    cut = Repository(str(shallow))
    assert cut.is_shallow() and not found.is_shallow()
    with pytest.raises(GitError, match="git fetch --unshallow"):
        cut.first_parent(cut.commit("HEAD"))


def test_changed_files(repo: GitRepo) -> None:
    filler = "".join(f"NAME_{i} = {i}\n" for i in range(40))
    start = repo.commit({"kept.py": "x = 1\n", "gone.py": "y = 1\n", "old.py": filler})
    repo.git("mv", "old.py", "new.py")
    end = repo.commit(
        {"kept.py": "x = 2\n", "gone.py": None, "added.py": "z = 1\n", "ü.py": "u\n"}
    )
    found = Repository(str(repo.path))
    assert sorted(found.changed_files(start, end), key=str) == sorted(
        [
            Change(None, "added.py"),
            Change("gone.py", None),
            Change("kept.py", "kept.py"),
            Change("old.py", "new.py"),
            Change(None, "ü.py"),
        ],
        key=str,
    )
    everything = found.changed_files(found.empty_tree(), start)
    assert {change.new_path for change in everything} == {
        "kept.py",
        "gone.py",
        "old.py",
    }


def test_file_history_follows_renames_and_first_parents(repo: GitRepo) -> None:
    first = repo.commit({"before.py": "x = 1\n"})
    repo.git("mv", "before.py", "after.py")
    renamed = repo.commit({})
    repo.git("switch", "--quiet", "--create", "feature")
    on_branch = repo.commit({"after.py": "x = 2\n"})
    repo.git("switch", "--quiet", "main")
    repo.commit({"other.py": "y = 1\n"})
    merged = repo.merge("feature")
    found = Repository(str(repo.path))

    history = found.file_history(merged, "after.py", 10)
    assert [v.commit.full for v in history] == [merged, renamed, first]
    assert on_branch not in [v.commit.full for v in history]
    assert [v.path for v in history] == ["after.py", "after.py", "before.py"]
    assert [v.commit.date for v in history] == [
        "2024-01-05",
        "2024-01-02",
        "2024-01-01",
    ]
    assert found.show(history[0].blob or "") == b"x = 2\n"
    assert history[1].blob == history[2].blob
    assert history[2].blob == found.blob(first, "before.py")
    assert found.blob(first, "after.py") is None
    assert len(found.file_history(merged, "after.py", 2)) == 2


def test_file_history_marks_a_deleted_file(repo: GitRepo) -> None:
    repo.commit({"a.py": "x = 1\n"})
    deleted = repo.commit({"a.py": None})
    back = repo.commit({"a.py": "x = 2\n"})
    history = Repository(str(repo.path)).file_history(back, "a.py", 10)
    assert [v.commit.full for v in history][:2] == [back, deleted]
    assert history[0].blob is not None
    assert history[1].blob is None
