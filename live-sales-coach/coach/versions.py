"""Editable generated documents with versions and an edit log.

Rules:
  - Every edit is logged with who changed it and when (and the old and new value).
  - A human edit is never overwritten. Regenerating saves a NEW version next to the
    edited one; the user chooses which version to keep.
  - Every operation re-reads the files from disk first, and an edit made against an
    older revision is refused (StaleEdit), so changes made elsewhere aren't lost.

Files (in the call folder):
  <name>.json         index: current version, versions list, edit log, revision
  <name>_v<N>.json    one file per version
"""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime
from pathlib import Path


class StaleEdit(Exception):
    """The document changed on disk since the caller last read it."""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write(p: Path, data) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


class DocStore:
    def __init__(self, folder: Path, name: str = "breakdown") -> None:
        self.folder = Path(folder)
        self.name = name
        self.index_path = self.folder / f"{name}.json"

    # ---- reading (always from disk) -------------------------------------------
    def exists(self) -> bool:
        return self.index_path.exists()

    def index(self) -> dict:
        if not self.index_path.exists():
            return {"name": self.name, "current": None, "versions": [], "log": [], "rev": 0,
                    "choice_pending": False}
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _vpath(self, vid: str) -> Path:
        return self.folder / f"{self.name}_{vid}.json"

    def load(self, vid: str | None = None) -> tuple[dict, dict]:
        """(index, data of the given or current version)."""
        idx = self.index()
        vid = vid or idx.get("current")
        if not vid:
            raise KeyError("no versions yet")
        return idx, json.loads(self._vpath(vid).read_text(encoding="utf-8"))

    def version_meta(self, idx: dict, vid: str) -> dict:
        for v in idx["versions"]:
            if v["id"] == vid:
                return v
        raise KeyError(vid)

    # ---- writing ----------------------------------------------------------------
    def _save_index(self, idx: dict) -> None:
        idx["rev"] = int(idx.get("rev", 0)) + 1
        _write(self.index_path, idx)

    def _check(self, idx: dict, base_rev: int | None) -> None:
        if base_rev is not None and int(base_rev) != int(idx.get("rev", 0)):
            raise StaleEdit("This was changed since you opened it. It has been reloaded; make your change again.")

    def add_generated(self, data: dict, by: str = "ai", note: str = "") -> str:
        """Save generated content as a new version. If the current version has human edits,
        it stays current and the user is asked to choose; otherwise the new one becomes current."""
        self.folder.mkdir(parents=True, exist_ok=True)
        idx = self.index()
        vid = f"v{len(idx['versions']) + 1}"
        _write(self._vpath(vid), data)
        idx["versions"].append({"id": vid, "kind": "generated", "created": _now(), "by": by,
                                "human_edited": False, "edits": 0, "approved": None, "note": note})
        cur = idx.get("current")
        if cur and self.version_meta(idx, cur)["human_edited"]:
            idx["choice_pending"] = True
            idx["log"].append({"when": _now(), "who": by, "action": "regenerated",
                               "detail": f"{vid} saved beside {cur}, which has your edits. Choose which to keep."})
        else:
            idx["current"] = vid
            idx["log"].append({"when": _now(), "who": by, "action": "generated", "detail": vid})
        self._save_index(idx)
        return vid

    def edit(self, path: list, value, who: str, base_rev: int | None = None, vid: str | None = None) -> dict:
        """Change one value inside the current (or given) version. Returns the new data."""
        idx = self.index()
        self._check(idx, base_rev)
        vid = vid or idx["current"]
        data = json.loads(self._vpath(vid).read_text(encoding="utf-8"))
        parent = data
        for key in path[:-1]:
            parent = parent[key]
        last = path[-1]
        if isinstance(parent, list):
            if not isinstance(last, int) or not -len(parent) <= last < len(parent):
                raise KeyError(f"bad path: {path}")
        elif last not in parent:
            raise KeyError(f"bad path: {path}")
        old = copy.deepcopy(parent[last])
        if old == value:
            return data
        parent[last] = value
        _write(self._vpath(vid), data)
        meta = self.version_meta(idx, vid)
        meta["human_edited"] = True
        meta["edits"] = int(meta.get("edits", 0)) + 1
        if meta.get("approved"):
            meta["approved"] = None          # changed after approval: review again
        idx["log"].append({"when": _now(), "who": who, "action": "edit", "version": vid,
                           "path": path, "old": old, "new": value})
        self._save_index(idx)
        return data

    def choose(self, vid: str, who: str, base_rev: int | None = None) -> None:
        idx = self.index()
        self._check(idx, base_rev)
        self.version_meta(idx, vid)
        idx["current"] = vid
        idx["choice_pending"] = False
        for v in idx["versions"]:
            v["kept"] = v["id"] == vid
        idx["log"].append({"when": _now(), "who": who, "action": "chose", "detail": vid})
        self._save_index(idx)

    def approve(self, who: str, base_rev: int | None = None) -> str:
        idx = self.index()
        self._check(idx, base_rev)
        if idx.get("choice_pending"):
            raise ValueError("Choose which version to keep first.")
        vid = idx["current"]
        self.version_meta(idx, vid)["approved"] = {"by": who, "at": _now()}
        idx["log"].append({"when": _now(), "who": who, "action": "approved", "detail": vid})
        self._save_index(idx)
        return vid

    def record(self, action: str, who: str, detail) -> None:
        idx = self.index()
        idx["log"].append({"when": _now(), "who": who, "action": action, "detail": detail})
        self._save_index(idx)

    def set_meta(self, key: str, value) -> None:
        idx = self.index()
        idx[key] = value
        self._save_index(idx)
