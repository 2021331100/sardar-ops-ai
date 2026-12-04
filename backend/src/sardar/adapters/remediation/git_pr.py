"""The infra/mesh Git repository and its revert pull requests (R11). Owner: Ebratul.

The only module that runs `git` (subprocess). Each scenario run gets its own local repository, built
from the run's Git change history: a baseline commit, then one commit per fixture commit with the
original author, date and message. A revert PR is a branch with a field-level patch of the causing
commit's own fields (never `git revert` and never a checkout of the previous file revision, which
would also undo later commits on the same file such as an EMERGENCY- change). CI parses the patched
manifest, checks the schema and pool values, and confirms that later commits are untouched.

Repositories live under `<db dir>/gitops/<db name>/<run id>/infra-mesh` (git-ignored runtime data).

Two API instances and the worker can work on the same run at once, so every sequence that changes a
repository (build, PR branch, CI's trial merge, merge, revert, branch delete) holds an exclusive file
lock on `<run id>/.git-lock`. A build that stops half-way leaves `<run id>/.building` behind and the next
call rebuilds the repository from scratch. CI's merge check uses `git merge-tree --write-tree` (git 2.38+)
and a trial `merge --no-commit` that is always aborted on older git.
"""
from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml

from sardar.domain.remediation.ports import SafetySnapshot

BOT_NAME = "sardar-ops-ai"
BOT_EMAIL = "sardar-ops-ai@kolapata.example"
_API = {"DestinationRule": "networking.istio.io/v1beta1", "VirtualService": "networking.istio.io/v1beta1",
        "ServiceEntry": "networking.istio.io/v1beta1", "Gateway": "networking.istio.io/v1beta1",
        "PeerAuthentication": "security.istio.io/v1beta1"}
_POSITIVE_SUFFIXES = ("maxConnections", "http1MaxPendingRequests", "http2MaxRequests", "maxRequestsPerConnection",
                      "maxRetries")


MERGE_TREE_WRITE_TREE = (2, 38)   # first git with `merge-tree --write-tree`


class GitError(RuntimeError):
    pass


def remove_tree(path: Path) -> None:
    """shutil.rmtree that also removes read-only files: git writes its objects read-only, and Windows
    refuses to delete those."""
    import stat

    def writable_then_retry(func: Any, target: str, _exc: Any) -> None:
        os.chmod(target, os.stat(target).st_mode | stat.S_IWRITE | stat.S_IREAD)
        func(target)

    shutil.rmtree(path, onerror=writable_then_retry)


@contextmanager
def file_lock(fh: Any) -> Iterator[None]:
    """Exclusive lock on an open file, blocking until it is free: `fcntl.flock` on POSIX, `msvcrt.locking` on
    Windows (which has no fcntl). Each holder opens the file itself, so threads of one process wait too."""
    try:
        import fcntl
    except ImportError:   # Windows
        import msvcrt

        fh.seek(0)
        while True:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)   # retries for about 10 s, then raises
                break
            except OSError:
                continue
        try:
            yield
        finally:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        return
    fcntl.flock(fh, fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)


@functools.lru_cache(maxsize=1)
def git_version() -> tuple[int, int]:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True, check=False).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _value(v: Any) -> Any:
    """Manifest value: integers stay integers so the YAML reads like a real manifest."""
    s = str(v) if v is not None else None
    return int(s) if s is not None and s.lstrip("-").isdigit() else s


def _get_path(doc: dict, dotted: str) -> Any:
    node: Any = doc.get("spec", {})
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _set_path(doc: dict, dotted: str, value: Any) -> None:
    node = doc.setdefault("spec", {})
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = _value(value)


def _dump(doc: dict) -> str:
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)


class GitRepo:
    """One run's infra/mesh repository."""

    def __init__(self, root: Path) -> None:
        self.root = root

    # ------------------------------------------------------------------ plumbing
    def git(self, *args: str, author: tuple[str, str] | None = None, date: str | None = None,
            check: bool = True) -> str:
        proc = self.run(*args, author=author, date=date)
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc.stdout

    def run(self, *args: str, author: tuple[str, str] | None = None,
            date: str | None = None) -> subprocess.CompletedProcess:
        name, email = author or (BOT_NAME, BOT_EMAIL)
        env = {**os.environ, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name,
               "GIT_COMMITTER_EMAIL": email, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
               "HOME": str(self.root.parent)}
        if date:
            env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
        return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", "-c", "core.autocrlf=false", *args],
                              cwd=self.root, env=env, capture_output=True, text=True, check=False)

    def exists(self) -> bool:
        return (self.root / ".git").exists()

    def head(self, ref: str = "main") -> str:
        return self.git("rev-parse", ref).strip()

    def read(self, path: str, ref: str = "main") -> dict:
        text = self.git("show", f"{ref}:{path}", check=False)
        return yaml.safe_load(text) or {} if text else {}

    def branch_exists(self, branch: str) -> bool:
        return bool(self.git("branch", "--list", branch).strip())

    def log(self, limit: int = 20) -> list[dict]:
        fmt = "%H%x1f%h%x1f%an%x1f%ae%x1f%aI%x1f%s%x1f%P"
        out = self.git("log", "main", f"-{limit}", f"--format={fmt}", check=False)
        rows = []
        for line in out.splitlines():
            sha, short, name, email, date, subject, parents = line.split("\x1f")
            rows.append({"sha": sha, "short": short, "author": email or name, "date": date, "subject": subject,
                         "merge": len(parents.split()) > 1})
        return rows


class GitPrAdapter:
    """GitPort for the saga: builds run repositories and manages revert PRs on them."""

    def __init__(self, db_path: str | Path) -> None:
        db = Path(db_path)
        self.base = db.parent / "gitops" / db.stem

    def repo(self, run_id: str) -> GitRepo:
        return GitRepo(self.base / run_id / "infra-mesh")

    @contextmanager
    def _locked(self, run_id: str) -> Iterator[None]:
        """Exclusive per-run lock across processes and threads (one open file description per holder)."""
        path = self.base / run_id / ".git-lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a+b") as fh, file_lock(fh):
            yield

    # ------------------------------------------------------------------ build
    def ensure(self, snapshot: SafetySnapshot) -> dict:
        """Create the run's repository from its Git history once; later calls return its head.
        A build that stopped half-way (its `.building` marker is still there) is thrown away and redone."""
        with self._locked(snapshot.run.id):
            return self._ensure(snapshot)

    def _ensure(self, snapshot: SafetySnapshot) -> dict:
        repo = self.repo(snapshot.run.id)
        building = repo.root.parent / ".building"
        if repo.exists() and not building.exists():
            return {"path": str(repo.root), "head": repo.head(), "created": False}
        if repo.root.exists():
            remove_tree(repo.root)
        repo.root.mkdir(parents=True, exist_ok=True)
        building.touch()
        repo.git("init", "-q", "-b", "main")
        commits = _commits(snapshot.changes, snapshot.run.sim_now)
        docs: dict[str, dict] = {}
        # baseline: every tracked field at the value before its first recorded change
        for _, changes in commits:
            for c in changes:
                doc = docs.setdefault(c.path, _manifest(c))
                if _get_path(doc, c.field) is None:
                    _set_path(doc, c.field, c.previous)
        first = commits[0][1][0].at if commits else snapshot.run.window_start
        self._write(repo, docs)
        repo.git("add", "-A")
        repo.git("commit", "-q", "--allow-empty", "-m", "baseline: infra/mesh manifests before the run window",
                 date=first.replace(microsecond=0).isoformat())
        for sha, changes in commits:
            head = changes[0]
            for c in changes:
                _set_path(docs.setdefault(c.path, _manifest(c)), c.field, c.current)
            self._write(repo, docs)
            repo.git("add", "-A")
            author = head.author or "unknown"
            message = (head.message or f"update {head.path}") + f"\n\nfixture-sha: {sha}" + \
                (f"\nchange-record: {head.change_record}" if head.change_record else "")
            repo.git("commit", "-q", "-m", message, author=(author.split("@")[0], author),
                     date=head.at.replace(microsecond=0).isoformat())
        head_sha = repo.head()
        building.unlink()
        return {"path": str(repo.root), "head": head_sha, "created": True}

    def _write(self, repo: GitRepo, docs: dict[str, dict]) -> None:
        for path, doc in docs.items():
            target = repo.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_dump(doc), encoding="utf-8", newline="\n")

    # ------------------------------------------------------------------ pull requests
    def preview(self, run_id: str, spec: dict) -> dict:
        """The patch the PR would contain, without writing anything."""
        repo = self.repo(run_id)
        doc = repo.read(spec["path"])
        before = _dump(doc)
        for f in spec["fields"]:
            _set_path(doc, f["field"], f["to_value"])
        return {"path": spec["path"], "before": before, "after": _dump(doc), "diff": _unified(before, _dump(doc),
                                                                                                spec["path"])}

    def open_pr(self, run_id: str, spec: dict) -> dict:
        """Branch + one commit with the field-level patch. Same branch again returns the same PR."""
        with self._locked(run_id):
            return self._open_pr(run_id, spec)

    def _open_pr(self, run_id: str, spec: dict) -> dict:
        repo = self.repo(run_id)
        branch = spec["branch"]
        base = repo.head("main")
        if not repo.branch_exists(branch):
            doc = repo.read(spec["path"])
            if not doc:
                raise GitError(f"{spec['path']} is not in infra/mesh at {base[:7]}")
            for f in spec["fields"]:
                live = _get_path(doc, f["field"])
                if f.get("from_value") is not None and str(live) != str(f["from_value"]):
                    raise GitError(f"precondition failed: {spec['path']} {f['field']} is {live} on main, "
                                   f"the patch expected {f['from_value']}")
            repo.git("checkout", "-q", "-b", branch, "main")
            try:
                for f in spec["fields"]:
                    _set_path(doc, f["field"], f["to_value"])
                (repo.root / spec["path"]).write_text(_dump(doc), encoding="utf-8", newline="\n")
                repo.git("add", spec["path"])
                repo.git("commit", "-q", "-m", spec["title"] + "\n\n" + spec.get("body", ""))
            finally:
                repo.git("checkout", "-q", "main")
        head = repo.head(branch)
        diff = repo.git("diff", f"main...{branch}")
        return {"branch": branch, "base": base, "head": head, "diff": diff, "path": spec["path"],
                "title": spec["title"], "state": "open"}

    def ci(self, run_id: str, pr: dict, spec: dict) -> list[dict]:
        """YAML parses, manifest schema holds, pool values are positive, later commits are untouched,
        the branch merges cleanly."""
        with self._locked(run_id):
            return self._ci(run_id, pr, spec)

    def _ci(self, run_id: str, pr: dict, spec: dict) -> list[dict]:
        repo = self.repo(run_id)
        checks: list[dict] = []
        text = repo.git("show", f"{pr['branch']}:{spec['path']}", check=False)
        try:
            doc = yaml.safe_load(text) or {}
            checks.append({"name": "yaml", "ok": True, "detail": f"{spec['path']} parses"})
        except yaml.YAMLError as exc:
            return [{"name": "yaml", "ok": False, "detail": str(exc)}]
        missing = [k for k in ("apiVersion", "kind", "metadata", "spec") if k not in doc]
        name_ok = isinstance(doc.get("metadata"), dict) and doc["metadata"].get("name")
        checks.append({"name": "schema", "ok": not missing and bool(name_ok),
                       "detail": "apiVersion, kind, metadata.name and spec present" if not missing and name_ok
                       else f"missing {', '.join(missing) or 'metadata.name'}"})
        bad = [f"{f['field']}={_get_path(doc, f['field'])}" for f in spec["fields"]
               if f["field"].endswith(_POSITIVE_SUFFIXES) and not _positive(_get_path(doc, f["field"]))]
        checks.append({"name": "values", "ok": not bad,
                       "detail": "connection-pool limits are positive integers" if not bad
                       else f"not a positive integer: {', '.join(bad)}"})
        patched = {f["field"]: str(f["to_value"]) for f in spec["fields"]}
        wrong = [k for k, v in patched.items() if str(_get_path(doc, k)) != v]
        checks.append({"name": "patch", "ok": not wrong,
                       "detail": f"only {', '.join(patched)} changed" if not wrong else f"not set: {', '.join(wrong)}"})
        main = repo.read(spec["path"])
        protected = [p for p in spec.get("protect", []) if p.get("field") and p["field"] not in patched]
        changed = [p for p in protected if str(_get_path(doc, p["field"])) != str(_get_path(main, p["field"]))]
        checks.append({
            "name": "later_commits_kept", "ok": not changed,
            "detail": ("kept " + ", ".join(f"{p['field']} from {p.get('sha', '')[:7]}"
                                           f"{' (' + p['change_record'] + ')' if p.get('change_record') else ''}"
                                           for p in protected)) if protected and not changed
            else "no later commit on this file" if not protected
            else "would undo " + ", ".join(p["field"] for p in changed),
        })
        clean = _merges_cleanly(repo, pr["branch"])
        checks.append({"name": "mergeable", "ok": clean,
                       "detail": "merges cleanly into main" if clean else "conflicts with main"})
        return checks

    def merge(self, run_id: str, pr: dict, message: str, approver: str) -> dict:
        with self._locked(run_id):
            repo = self.repo(run_id)
            if pr.get("merge_sha") and repo.git("cat-file", "-t", pr["merge_sha"], check=False).strip() == "commit":
                return {"merge_sha": pr["merge_sha"], "already": True}
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--no-ff", "-m", f"{message}\n\nApproved-by: {approver}", pr["branch"])
            return {"merge_sha": repo.head("main"), "already": False}

    def close(self, run_id: str, pr: dict) -> dict:
        with self._locked(run_id):
            repo = self.repo(run_id)
            if repo.branch_exists(pr["branch"]):
                repo.git("branch", "-q", "-D", pr["branch"])
            return {"branch": pr["branch"], "state": "closed"}

    def revert_merge(self, run_id: str, pr: dict) -> dict:
        with self._locked(run_id):
            repo = self.repo(run_id)
            repo.git("checkout", "-q", "main")
            repo.git("revert", "--no-edit", "-m", "1", pr["merge_sha"])
            return {"revert_sha": repo.head("main")}

    def values(self, run_id: str, path: str, fields: Iterable[str], ref: str = "main") -> dict[str, str | None]:
        doc = self.repo(run_id).read(path, ref)
        return {f: (None if (v := _get_path(doc, f)) is None else str(v)) for f in fields}

    def log(self, run_id: str, limit: int = 20) -> list[dict]:
        repo = self.repo(run_id)
        return repo.log(limit) if repo.exists() else []


def _merges_cleanly(repo: GitRepo, branch: str) -> bool:
    """Whether `branch` merges into main without conflicts. Called with the run's lock held."""
    if git_version() >= MERGE_TREE_WRITE_TREE:
        # exit 0: clean, 1: conflicts, anything else: an error (treated as not mergeable)
        return repo.run("merge-tree", "--write-tree", "main", branch).returncode == 0
    # older git: a trial merge in the working tree on main, always undone
    repo.git("checkout", "-q", "main")
    try:
        return repo.run("merge", "--no-commit", "--no-ff", branch).returncode == 0
    finally:
        repo.run("merge", "--abort")
        repo.run("reset", "-q", "--hard", "main")


def _positive(v: Any) -> bool:
    return str(v).isdigit() and int(str(v)) > 0


def _manifest(change: Any) -> dict:
    kind = change.object_kind or "DestinationRule"
    name = change.object_name or Path(change.path or "object").stem
    return {"apiVersion": _API.get(kind, "networking.istio.io/v1beta1"), "kind": kind,
            "metadata": {"name": name, "namespace": "payments"},
            "spec": {"host": f"{name}.payments.svc.cluster.local"}}


def _commits(changes: Iterable[Any], until: Any) -> list[tuple[str, list[Any]]]:
    """Git changes with a path and a field, grouped by commit, oldest first."""
    groups: dict[str, list[Any]] = {}
    for c in sorted(changes, key=lambda c: c.at):
        if c.source != "git" or not c.path or not c.field or c.at > until:
            continue
        groups.setdefault(c.sha or c.id, []).append(c)
    return sorted(groups.items(), key=lambda kv: kv[1][0].at)


def _unified(before: str, after: str, path: str) -> str:
    import difflib

    return "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile=f"a/{path}", tofile=f"b/{path}"))
