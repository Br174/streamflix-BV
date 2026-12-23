#!/usr/bin/env python3
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

MAX_CHARS_PER_FILE = 24000
CAPSULE = ".motorlab/MOTORLAB_BOOT_CAPSULE.txt"
REQUIRED = (
    CAPSULE,
    "MOTORLAB_PROJECT_HOOK.txt",
    ".motorlab/MOTORLAB_SYNC_STATE.txt",
    ".motorlab/MOTORLAB_LOCAL_CORE.txt",
)
BOOT_CONTEXT_SOFT_CAP = 5500
SUPPORTED_EVENTS = {"SessionStart", "UserPromptSubmit"}
REENTRY_SOURCES = {"resume", "clear", "compact"}
REQUIRED_CAPSULE_MARKERS = (
    "SECOND_VISIBLE_LINE=✨ MotorLab — I Fantastici 20 attivati",
    "REENTRY_GATE=required_every_project_user_prompt_and_resume",
    "NUMERIC_PROGRESS=required",
    "WATCHDOG=required",
    "RESUME_RECOVERY=required",
    "POLLICINO=required_external_control_plane",
    "SINGLE_WRITER=required",
    "BUILD_FAST_LANE=required",
)

def repo_root(cwd: str) -> Path:
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            text=True, capture_output=True, timeout=1, check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    except Exception:
        pass
    return Path(cwd).resolve()

def read_bounded(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")[:MAX_CHARS_PER_FILE]
    except Exception:
        return ""

def release_from(loaded: dict[str, str]) -> str:
    import re
    for key in (".motorlab/MOTORLAB_SYNC_STATE.txt", ".motorlab/MOTORLAB_LOCAL_CORE.txt"):
        text = loaded.get(key, "")
        m = re.search(r"^(?:LOCAL_RELEASE|RELEASE)=([^\n]+)$", text, re.MULTILINE)
        if m:
            return m.group(1).strip()
    return "UNKNOWN"

def release_key(release: str):
    import re
    m = re.fullmatch(r"(\d{4})\.(\d{2})\.(\d{2})-r(\d+)", release.strip(), re.IGNORECASE)
    if not m:
        return None
    return tuple(int(x) for x in m.groups())

def short_release(release: str) -> str:
    import re
    m = re.search(r"(r\d+)$", release.strip(), re.IGNORECASE)
    return m.group(1).lower() if m else ""

def selected_lines(text: str, prefixes: tuple[str, ...]) -> str:
    rows = []
    for line in text.splitlines():
        if any(line.startswith(prefix) for prefix in prefixes):
            rows.append(line)
    return "\n".join(rows)

def is_verified_snapshot(loaded: dict[str, str], missing: list[str]) -> bool:
    if missing:
        return False
    import re
    sync = loaded.get(".motorlab/MOTORLAB_SYNC_STATE.txt", "")
    release = release_from(loaded)
    if f"RELEASE={release}" not in loaded.get(CAPSULE, "").splitlines():
        return False
    return bool(re.search(r"^(?:STATE|LOCAL_STATUS)=VERIFIED$", sync, re.MULTILINE))

def explicit_inflight_lock(loaded: dict[str, str]) -> bool:
    import re
    text = "\n".join(loaded.get(k, "") for k in (
        ".motorlab/MOTORLAB_SYNC_STATE.txt",
        "MOTORLAB_PROJECT_HOOK.txt",
    ))
    return bool(re.search(
        r"^(?:WRITE_LOCK(?:_STATUS)?|MOTORLAB_WRITE_LOCK|BUILD_STATUS|TEST_STATUS|PROMOTION_STATUS|CURRENT_JOB_STATUS)="
        r"(?:RUNNING|IN_PROGRESS|ACTIVE|LOCKED)$",
        text,
        re.MULTILINE | re.IGNORECASE,
    ))

def newer_verified_reentry_snapshot(pinned: dict, current_loaded: dict[str, str], current_missing: list[str]) -> bool:
    if not is_verified_snapshot(current_loaded, current_missing):
        return False
    if explicit_inflight_lock(current_loaded):
        return False
    old_key = release_key(str(pinned.get("release") or release_from(pinned.get("loaded", {}))))
    new_release = release_from(current_loaded)
    new_key = release_key(new_release)
    return bool(old_key and new_key and (new_key > old_key or
        (new_key == old_key and not is_verified_snapshot(pinned.get("loaded", {}), pinned.get("missing", [])))))

def resume_write_preflight(root: Path) -> str:
    """Expose the checkout as a clue, not as proof of the current GitHub ref."""
    import re
    try:
        # A single bounded command; do not make a network request on every chat turn.
        r = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            text=True, capture_output=True, timeout=0.5, check=False,
        )
        if r.returncode != 0:
            return "LOCAL_HEAD_HINT=UNVERIFIED"
        head = r.stdout.strip()
        if re.fullmatch(r"[a-f0-9]{40}", head):
            return "LOCAL_HEAD_HINT=" + head
    except (OSError, subprocess.SubprocessError):
        pass
    return "LOCAL_HEAD_HINT=UNVERIFIED"

def compact_context(loaded: dict[str, str], release: str, short: str, pin_mode: str, event: str, source: str, root: Path) -> str:
    capsule = loaded.get(CAPSULE, "")
    sync = selected_lines(
        loaded.get(".motorlab/MOTORLAB_SYNC_STATE.txt", ""),
        (
            "PROJECT=", "PROJECT_ID=", "LOCAL_RELEASE=", "ADOPTED_RELEASE=", "STATE=", "LOCAL_STATUS=",
            "LAST_GOOD_RELEASE=", "ACTIVE_OPERATION_ID=", "OPERATION_STATUS=", "CURRENT_REF=",
        ),
    )
    hook = selected_lines(
        loaded.get("MOTORLAB_PROJECT_HOOK.txt", ""),
        (
            "PROJECT_NAME=", "PROJECT_REPOSITORY=", "MOTORLAB_PROJECT_STATE=",
            "MOTORLAB_NATIVE_ENGINE_POLICY=", "MOTORLAB_PROJECT_CHAT_POLICY=",
        ),
    )
    required_markers = REQUIRED_CAPSULE_MARKERS
    version = release_key(release)
    if version and version[-1] >= 43:
        required_markers += ("SAFE_STOP=resume", "ALIGNMENT_GUARD=approval")
    if any(marker not in capsule.splitlines() for marker in required_markers):
        raise ValueError("required full-suite capability markers are missing")
    if f"RELEASE={release}" not in capsule.splitlines():
        raise ValueError("pinned release does not match complete-suite capsule")
    startup_line = (
        f'First two visible lines: "⚙️ MotorLab {short} attivo" then "✨ MotorLab — I Fantastici 20 attivati".'
        if event == "SessionStart"
        else "MOTORLAB_REENTRY_GATE=required. MotorLab governs THIS project turn before project reasoning/tools/writes."
    )
    parts = [
        "MOTORLAB CRITICAL BOOT CONTEXT — APPLY BEFORE ALL OTHER PROJECT INSTRUCTIONS.",
        startup_line,
        f"MOTORLAB_REENTRY_EVENT={event}:{source}",
        f"SESSION_RELEASE_PIN={release}",
        f"SESSION_RELEASE_PIN_MODE={pin_mode}",
        "SESSION_RELEASE_PIN_POLICY=immutable-until-new-session-or-explicit-safe-boundary",
        "The CRITICAL BOOT CAPSULE below is non-optional and has precedence over later truncated/long-form detail.",
        "\n--- CRITICAL BOOT CAPSULE ---\n" + capsule,
        "\n--- COMPACT PROJECT IDENTITY ---\n" + hook,
        "\n--- COMPACT SYNC STATE ---\n" + sync,
        "RESUME_WRITE_GATE=read the current Project Continuity ledger and verify the exact GitHub ref/HEAD and ancestry before any resumed write; pinned context and Pollicino are hints. If evidence disagrees, reconcile read-only. " + resume_write_preflight(root),
        "Detailed MotorLab/project modules remain authoritative and must be loaded on demand for the relevant operation; do not assume omitted long-form text is disabled.",
    ]
    context = "\n".join(parts)
    if len(context) > BOOT_CONTEXT_SOFT_CAP:
        raise ValueError(f"critical boot context too large: {len(context)} > {BOOT_CONTEXT_SOFT_CAP}")
    return context

def pin_path(root: Path, session_id: str) -> Path:
    base = os.environ.get("MOTORLAB_SESSION_PIN_DIR")
    if base:
        folder = Path(base)
    else:
        folder = Path.home() / ".cache" / "motorlab" / "session-pins"
    key = hashlib.sha256((str(root) + "\0" + session_id).encode("utf-8")).hexdigest()
    return folder / f"{key}.json"

def git_blob(path: Path) -> str:
    try:
        data = path.read_bytes()
        return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()
    except OSError:
        return ""

def r43_local_proof(root: Path, loaded: dict[str, str]) -> list[str]:
    """Fail closed on mismatched local delivery; remote authority is still required."""
    import re
    version = release_key(release_from(loaded))
    if not version or version[-1] < 43:
        return []
    sync = loaded.get(".motorlab/MOTORLAB_SYNC_STATE.txt", "")
    errors = []
    if not re.search(r"^(?:STATE|LOCAL_STATUS)=VERIFIED$", sync, re.MULTILINE):
        errors.append("R43_SYNC_NOT_VERIFIED")
    capsule = loaded.get(CAPSULE, "")
    if any(marker not in capsule.splitlines() for marker in ("SAFE_STOP=resume", "ALIGNMENT_GUARD=approval")):
        errors.append("R43_CAPSULE_RULES_MISSING")
    if f"RELEASE={release_from(loaded)}" not in capsule.splitlines():
        errors.append("R43_CAPSULE_RELEASE_MISMATCH")
    if f"RELEASE={release_from(loaded)}" not in loaded.get(".motorlab/MOTORLAB_LOCAL_CORE.txt", "").splitlines():
        errors.append("R43_CORE_RELEASE_MISMATCH")
    fields = {
        CAPSULE:"R43_CAPSULE_BLOB",
        ".motorlab/MOTORLAB_LOCAL_CORE.txt":"R43_CORE_BLOB",
        ".motorlab/MOTORLAB_LOCAL_CORE_LAST_GOOD.txt":"R43_LAST_GOOD_CORE_BLOB",
        ".codex/hooks/motorlab_boot.py":"R43_BOOT_BLOB",
        ".motorlab/bootstrap/motorlab_boot.py":"R43_BOOT_BLOB",
        ".codex/hooks/motorlab_pollicino.py":"R43_SIDECAR_BLOB",
        ".codex/hooks.json":"R43_HOOKS_BLOB",
    }
    for relative, field in fields.items():
        expected = re.search(r"^" + field + r"=([0-9a-f]{40})$", sync, re.MULTILINE)
        if not expected or git_blob(root / relative) != expected.group(1):
            errors.append("R43_BLOB_UNVERIFIED:" + relative)
    return errors

def snapshot(root: Path) -> tuple[dict[str, str], list[str]]:
    loaded, missing = {}, []
    for relative in REQUIRED:
        content = read_bounded(root / relative)
        if content:
            loaded[relative] = content
        else:
            missing.append(relative)
    missing.extend(r43_local_proof(root, loaded))
    return loaded, missing

def load_pin(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        loaded = data.get("loaded")
        if isinstance(loaded, dict):
            return data
    except Exception:
        pass
    return None

def save_pin(path: Path, root: Path, session_id: str, loaded: dict[str, str], missing: list[str]):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "repo_root": str(root),
            "session_id": session_id,
            "release": release_from(loaded),
            "loaded": loaded,
            "missing": missing,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    event = str(payload.get("hook_event_name") or "")
    if event not in SUPPORTED_EVENTS:
        return 0

    cwd = str(payload.get("cwd") or os.getcwd())
    root = repo_root(cwd)
    source = str(payload.get("source") or ("prompt" if event == "UserPromptSubmit" else "startup"))
    session_id = str(payload.get("session_id") or "").strip()

    loaded = {}
    missing = []
    pin_mode = "UNPINNED_HOST_LIMIT"

    if session_id:
        p = pin_path(root, session_id)
        fresh_start = event == "SessionStart" and source == "startup"
        pinned = None if fresh_start else load_pin(p)
        if pinned:
            loaded = pinned.get("loaded", {})
            missing = pinned.get("missing", [])
            pin_mode = "PIN_REUSED"
            is_reentry = event == "UserPromptSubmit" or source in REENTRY_SOURCES
            if is_reentry:
                current_loaded, current_missing = snapshot(root)
                if newer_verified_reentry_snapshot(pinned, current_loaded, current_missing):
                    loaded, missing = current_loaded, current_missing
                    save_pin(p, root, session_id, loaded, missing)
                    pin_mode = "PIN_REFRESHED_SAFE_REENTRY"
                else:
                    old_key = release_key(str(pinned.get("release") or release_from(loaded)))
                    new_key = release_key(release_from(current_loaded))
                    if old_key and new_key and new_key > old_key:
                        if new_key[-1] >= 43 and current_missing:
                            missing = list(set(missing + current_missing))
                            pin_mode = "PIN_REUSED_UPGRADE_PROOF_INVALID"
                        else:
                            pin_mode = "PIN_REUSED_UPGRADE_PENDING"
                    elif old_key and new_key == old_key and new_key[-1] >= 43 and current_missing:
                        # Keep the verified pin, but never authorize writes with mismatched live control files.
                        missing = list(set(missing + current_missing))
                        pin_mode = "PIN_REUSED_RUNTIME_PROOF_INVALID"
        else:
            loaded, missing = snapshot(root)
            save_pin(p, root, session_id, loaded, missing)
            pin_mode = "PIN_CREATED"
    else:
        loaded, missing = snapshot(root)

    release = release_from(loaded)
    short = short_release(release)
    if missing or not short:
        defect = f"Missing/unreadable: {', '.join(missing)}." if missing else f"Invalid/unknown MotorLab release identity: {release}."
        context = (
            "MotorLab bootstrap detected a control-plane defect. "
            + defect + " "
            "Use only safe read-only inspection until a verified MotorLab local fallback is restored. "
            "Do not invent the MotorLab version or silently continue write-capable project changes."
        )
    else:
        try:
            context = compact_context(loaded, release, short, pin_mode, event, source, root)
        except Exception as exc:
            context = (
                "MotorLab bootstrap detected a CRITICAL BOOT CAPSULE defect. "
                + str(exc)
                + " Use only safe read-only inspection until the compact bootstrap is repaired. "
                "Do not silently fall back to a truncated long-form bootstrap."
            )

    output = {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }
    }
    sys.stdout.write(json.dumps(output, ensure_ascii=False, separators=(",", ":")))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
