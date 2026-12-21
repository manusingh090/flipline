import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from repos import GitRepo

from flipline import history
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


def test_a_git_program_in_the_analysed_folder_never_runs(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.name == "nt":
        whoami = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
        shutil.copy(whoami, repo.path / "git.exe")
    else:
        (repo.path / "git").write_text("#!/bin/sh\nexit 7\n")
        (repo.path / "git").chmod(0o755)
    monkeypatch.chdir(repo.path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", os.environ["PATH"]]))
    # Set by some tools, it would hide that Windows looks in the current folder.
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    assert Path(Repository(".").path).resolve() == repo.path.resolve()


@pytest.mark.skipif(os.name != "nt", reason="the stand-in git below covers this")
def test_a_timeout_is_kept_while_git_waits_for_another_program(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A partial clone that lacks every object asks ssh for it, and ssh hangs. How
    # Git asks for a missing object differs between versions, so elsewhere a
    # stand-in for `git` shows the same thing.
    for name, value in (
        ("core.repositoryformatversion", "1"),
        ("extensions.partialclone", "origin"),
        ("remote.origin.promisor", "true"),
        ("remote.origin.url", "ssh://nowhere.invalid/x"),
        ("core.sshCommand", "sleep 12; false"),
    ):
        repo.git("config", name, value)
    monkeypatch.setenv("FLIPLINE_GIT_TIMEOUT", "1.5")
    found = Repository(str(repo.path))
    started = time.monotonic()
    with pytest.raises(GitError, match=r"^git timed out after 1\.5 s$"):
        found.run("cat-file", "blob", "1" * 40)
    assert time.monotonic() - started < 6


@pytest.mark.skipif(os.name == "nt", reason="Windows runs git.exe, not a script")
def test_a_timeout_is_kept_while_a_program_git_started_holds_the_output(
    repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = shutil.which("git")
    assert real is not None
    folder = tmp_path / "bin"
    folder.mkdir()
    stand_in = folder / "git"
    stand_in.write_text(
        "#!/bin/sh\n"
        'case " $* " in *" cat-file "*) sleep 12 & sleep 12; exit 1;; esac\n'
        f'exec "{real}" "$@"\n'
    )
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(folder), os.environ["PATH"]]))
    monkeypatch.setenv("FLIPLINE_GIT_TIMEOUT", "1.5")
    found = Repository(str(repo.path))
    assert found.program == str(stand_in)
    started = time.monotonic()
    with pytest.raises(GitError, match=r"^git timed out after 1\.5 s$"):
        found.run("cat-file", "blob", "1" * 40)
    assert time.monotonic() - started < 6


def test_git_dir_does_not_replace_the_given_repository(
    repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wanted = repo.commit({"a.py": "x = 1\n"})
    other = GitRepo(tmp_path / "other")
    other.commit({"b.py": "x = 2\n"})
    monkeypatch.setenv("GIT_DIR", str(other.path / ".git"))
    assert Repository(str(repo.path)).commit("HEAD").full == wanted


def test_a_path_is_never_a_pattern(repo: GitRepo) -> None:
    # Windows can't hold a file called `*.py`, but a commit made elsewhere can.
    blob = repo.git("hash-object", "-w", "--stdin")
    for name in ("a1.py", "a[1].py", "*.py", ":x.py"):
        entry = f"100644,{blob},{name}"
        repo.git(
            "-c",
            "core.protectNTFS=false",
            "update-index",
            "--add",
            "--cacheinfo",
            entry,
        )
    repo.git("commit", "--quiet", "-m", "files")
    found = Repository(str(repo.path))
    head = found.commit("HEAD").full
    for name in ("a[1].py", "*.py", ":x.py"):
        (version,) = found.file_history(head, name, 10)
        assert (version.path, version.blob) == (name, blob)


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
    for name in ("nosuchrev", "HEAD~5", "--all", "^HEAD", first[:10] + ":a.py"):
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


@pytest.mark.skipif(os.name != "nt", reason="only Windows needs a job object")
def test_stopping_git_ends_what_it_started_and_nothing_else() -> None:
    # `taskkill /T` did this before, but it also ended processes whose long-gone
    # parent had Git's process id; the job holds exactly what Git started. Here cmd
    # stands in for Git and ping for the ssh it starts, which holds the output.
    system = Path(os.environ["SystemRoot"]) / "System32"
    other = subprocess.Popen([str(system / "ping.exe"), "-n", "30", "127.0.0.1"])
    git = subprocess.Popen(
        [str(system / "cmd.exe"), "/c", "ping -n 30 127.0.0.1"],
        stdout=subprocess.PIPE,
        creationflags=history._START_FLAGS,
    )
    job = history._hold(git.pid)
    try:
        assert job is not None
        time.sleep(1)
        history._stop(git, job)
        started = time.monotonic()
        assert git.stdout is not None
        git.stdout.read()
        assert time.monotonic() - started < 5
        assert other.poll() is None
    finally:
        history._close_job(job)
        other.kill()
        other.wait()


def test_a_folder_called_git_on_the_path_is_passed_over(
    repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decoy = tmp_path / "decoy"
    (decoy / ("git.exe" if os.name == "nt" else "git")).mkdir(parents=True)
    monkeypatch.setenv("PATH", os.pathsep.join([str(decoy), os.environ["PATH"]]))
    real = shutil.which("git")
    assert real is not None
    found = Repository(str(repo.path))
    assert Path(found.program).resolve() == Path(real).resolve()


def test_a_bare_repository_is_a_repository(repo: GitRepo, tmp_path: Path) -> None:
    wanted = repo.commit({"a.py": "x = 1\n"})
    bare = tmp_path / "bare.git"
    subprocess.run(
        ["git", "clone", "--quiet", "--bare", str(repo.path), str(bare)],
        check=True,
        capture_output=True,
    )
    assert Repository(str(bare)).commit("HEAD").full == wanted


def test_a_failing_git_command_says_what_git_said(repo: GitRepo) -> None:
    repo.commit({"a.py": "x = 1\n"})
    missing = "0" * 40
    done = subprocess.run(
        ["git", "cat-file", "-t", missing],
        cwd=repo.path,
        capture_output=True,
        text=True,
        check=False,
    )
    said = done.stderr.strip().splitlines()
    assert done.returncode != 0 and len(said) == 1
    with pytest.raises(GitError) as raised:
        Repository(str(repo.path)).is_folder(missing)
    assert str(raised.value) == f"git cat-file failed: {said[0]}"


def test_a_submodule_is_no_changed_file(repo: GitRepo) -> None:
    repo.commit({"a.py": "x = 1\n"})
    # A gitlink names a commit of another repository, which is not in this one.
    commits = []
    for number in (1, 2):
        repo.git(
            "update-index", "--add", "--cacheinfo", f"160000,{str(number) * 40},sub"
        )
        repo.git("commit", "--quiet", "-m", f"submodule {number}")
        commits.append(repo.head())
    assert Repository(str(repo.path)).changed_files(*commits) == []
