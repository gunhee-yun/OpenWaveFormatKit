# SPDX-License-Identifier: Apache-2.0
"""Safe file writing for the kit's tools. Python 3.8+ standard library only.

Every tool of the kit that writes a file does it through this module. One identical copy sits in each skill folder
(skills stay self-contained); tests/test_tools.py checks that the copies are equal.

The rules:
  * the content goes to a NEW temporary file with a unique name in the target's own folder (tempfile.mkstemp: it never
    reuses or truncates a name that already exists, so a file of yours called x.tmp is safe);
  * the file is flushed and fsync'ed, and only after the whole content was produced successfully it is moved into place
    with os.replace; on any failure (error, Ctrl-C, a refusal) the temporary file is removed and the target stays as it was;
  * the target is refused (Refused, nothing written) when it is a folder, a link, when it is one of the files the tool reads
    (`protect`: the same file through a link, another spelling or another letter case counts), and when it already exists
    and is neither PROVEN to be byte for byte what the tool wrote earlier (`ours(path)` is true) nor allowed by the user's
    explicit --overwrite. An input is never replaced, not even with --overwrite. A weak sign (a field in the file, a name, a
    first line) is not a proof; the tools use stamp()/stamp_ok() below (a sha256 of the whole file inside the file) or a hash in
    their manifest, so an edited copy, or a file of another program, is never taken for the tool's own. When in doubt: refuse.
  * a file that is read-only for you is not replaced without --overwrite, and a replaced file keeps the permission bits of the
    old one (a private 0600 dump stays private; on Windows the read-only flag is cleared for the move and set again).
  * the stamp names what it proves: the tool (`written_by`), the sha256 of the whole content and, for a file that is the user's own
    data (a dump), its place (`written_for`, the real path). A copy of a dump in another place, or a rename, is a file of yours: the
    place does not match. A build folder's manifest is bound to its content only (it lists libraries by sha256), so a folder built
    on Windows and on Linux, or copied between them, still holds one manifest that this tool can prove.
  * console() makes the tool's console output safe against a character the console code page cannot show.
"""
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time



class Refused(Exception):
    """Writing the file would damage something that is not the tool's own output. The message says what and what to do."""


def same_file(a, b):
    try:
        return os.path.samefile(a, b)  # compares the files themselves: links, spelling and letter case do not matter
    except OSError:
        return False


def refuse_dash(*paths):
    """A path that starts with '-' is almost always an option that was typed wrong (--help, -h): refuse it. ./-x is fine."""
    for p in paths:
        if isinstance(p, str) and p.startswith("-"):
            raise Refused(f"the name {p!r} starts with a dash, so it is probably a misspelt option (try --help); "
                          f"write ./{p} if you really mean a file or folder with that name")


def console():
    """stdout and stderr must not fail on a name the console code page cannot show (a pipe on Korean Windows is cp949)."""
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(errors="backslashreplace")


KEY = b'"written_by_check":"'
FOR = re.compile(rb'"written_for":("(?:[^"\\]|\\.)*")')
BY = re.compile(rb'"written_by":("(?:[^"\\]|\\.)*")')


def target_key(path):
    """The name a stamp is bound to: the real path of the file, in the spelling the system compares (letter case on Windows)."""
    p = os.path.abspath(path)
    return os.path.normcase(os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)))  # the folder's real path (links, 8.3 names), the file's own name


def _stamp_span(path):
    """Offset of the 64 digits of the stamp in the first line of `path`, or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(1 << 16)
    except OSError:
        return None
    line = head.split(b"\n", 1)[0]
    at = line.find(KEY)
    if at < 0 or line.count(KEY) != 1:
        return None
    off = at + len(KEY)
    return off if re.fullmatch(rb"[0-9a-f]{64}\"", line[off:off + 65]) else None


def _digest(path, off):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read(off))
        f.seek(64, 1)
        h.update(b"0" * 64)
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def stamp(path):
    """Write the stamp into the finished file `path`. Its first line must hold "written_by_check":"<64 zeros>" (the placeholder);
    the zeros become the sha256 of the whole file as it is now, with those 64 digits counted as zeros."""
    off = _stamp_span(path)
    if off is None:
        raise ValueError("no stamp placeholder in the first line")
    digest = _digest(path, off)
    with open(path, "r+b") as f:
        f.seek(off)
        f.write(digest.encode("ascii"))


def stamp_ok(path, place=None, tool=None, bound=True):
    """True when `path` is byte for byte a file that stamp() finished: the stamp matches the whole file; when `tool` is given the
    first line says that tool wrote it (`written_by`: another tool's stamped file is not ours); and when `bound` (the default) `written_for`
    in the first line is the real path of `path` (or of `place`, the name the file will have once a temporary file is moved there).
    An edit anywhere (even one digit) gives False; so does a plain copy of a bound file into another place or under another name: it
    is a file of yours, not the tool's output. bound=False checks the content and the tool only (a build folder's manifest)."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        off = _stamp_span(path)
        if off is None:
            return False
        with open(path, "rb") as f:
            line = f.read(1 << 16).split(b"\n", 1)[0]
            f.seek(off)
            have = f.read(64).decode("ascii")
        if have == "0" * 64 or have != _digest(path, off):
            return False
        if tool is not None:
            by = BY.findall(line)
            if len(by) != 1 or json.loads(by[0].decode("utf-8")) != tool:
                return False
        if not bound:
            return True
        found = FOR.findall(line)
        return len(found) == 1 and json.loads(found[0].decode("utf-8")) == target_key(place or path)
    except (OSError, ValueError):
        return False


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Lock:
    """A lock file in a folder for the short time two runs must not change files together (O_EXCL: one process creates it).
    Waits up to `wait` seconds, then Refused. A lock left by a killed process is named in the message: delete it by hand."""

    def __init__(self, folder, name=".owfk.lock", wait=20.0):
        self.path, self.wait, self.held = os.path.join(folder, name), float(os.environ.get("OWFK_LOCK_WAIT") or wait), False  # the variable is a test hook

    def __enter__(self):
        end = time.time() + self.wait
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if time.time() > end:
                    raise Refused(f"another run is writing in this folder (lock file {self.path}); try again, or delete that file if no run is active")
                time.sleep(0.05)
                continue
            except OSError as e:
                raise Refused(f"cannot create the lock file {self.path}: {e.strerror or e}")
            self.held = True
            os.close(fd)
            return self

    def __exit__(self, *exc):
        if self.held:
            try:
                os.remove(self.path)
            except OSError:
                pass
        return False


def check_target(target, protect=(), ours=None, overwrite=False):
    """Raise Refused when writing `target` could damage a file."""
    if os.path.isdir(target):
        raise Refused(f"{target} is a folder")
    if os.path.islink(target) and not overwrite:
        raise Refused(f"{target} is a link; give the real file name, or pass --overwrite to replace the link itself")
    if os.name == "nt" and ":" in os.path.basename(target):
        raise Refused(f"{target}: a ':' in the file name would write into an alternate data stream of another file; choose another name")
    if os.path.lexists(target) and not os.path.islink(target) and not os.path.isfile(target):
        raise Refused(f"{target} is not a regular file (a device or pipe)")
    for path in protect:
        if same_file(target, path) or same_file(os.path.abspath(target), path):  # the second spelling is where the file really goes
            raise Refused(f"{target} is a file this tool reads ({path}); refusing to overwrite it")
    if os.path.lexists(target) and not overwrite:
        if not (ours and ours(target)):
            raise Refused(f"{target} already exists and this tool cannot prove it is exactly what it wrote earlier (a file of yours, an edited copy, "
                          "or a file of another program); refusing to overwrite it (choose a new name, or pass --overwrite to replace it on purpose)")
        if not os.access(target, os.W_OK):
            raise Refused(f"{target} is read-only for you; refusing to replace it (choose a new name, or pass --overwrite)")
    folder = os.path.dirname(os.path.abspath(target))
    if not os.path.isdir(folder):
        raise Refused(f"the folder {folder} does not exist")


def rm(path):
    """Remove a file; on Windows a read-only flag is cleared first (it would stop the removal and leave the file behind)."""
    try:
        os.remove(path)
    except PermissionError:
        if os.name != "nt":
            raise
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        os.remove(path)


def old_mode(target):
    """Permission bits of the regular file `target` that will be replaced, else None."""
    try:
        if os.path.isfile(target) and not os.path.islink(target):
            return os.stat(target).st_mode & 0o7777
    except OSError:
        pass
    return None


def readonly_nt(mode):
    return os.name == "nt" and mode is not None and not mode & stat.S_IWRITE


def keep_mode(tmp, target):
    """The file that replaces `target` gets its permission bits (best effort). Not on Windows, where the only bit is the
    read-only flag: it would stop the move, so publish() sets it after the move."""
    if os.name == "nt":
        return
    try:
        m = old_mode(target)
        if m is not None:
            os.chmod(tmp, m)
    except OSError:
        pass


def after_move(target, mode):
    if readonly_nt(mode):
        try:
            os.chmod(target, stat.S_IREAD)
        except OSError:
            pass


def publish(tmp, target, **rules):
    """Move the finished file `tmp` (in the same folder as `target`) to `target`, after the checks. `tmp` stays when this fails."""
    check_target(target, **rules)
    mode = old_mode(target)
    keep_mode(tmp, target)
    try:
        if readonly_nt(mode):
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD)  # only reached with --overwrite: check_target refused it otherwise
        try:
            os.replace(tmp, target)
        except OSError:
            after_move(target, mode)  # not replaced: the old file is read-only again
            raise
    except OSError as e:
        raise Refused(f"cannot replace {target}: {e.strerror or e}; the older file, if any, is unchanged")
    after_move(target, mode)


class NotRestored(Refused):
    """Several files were being replaced, it failed, and putting the old ones back failed too. `kept`: the files that now hold
    the only copy of an old content; the caller must not remove them or their folder."""

    def __init__(self, message, kept):
        super().__init__(message)
        self.kept = kept


def _set_aside(backup, safe):
    """Move a backup that could not be put back to `safe`, next to its target and out of the temporary folder. Best effort, and
    it never raises: whoever reports looks on the disk for where the file is."""
    try:
        os.replace(backup, safe)
    except BaseException:  # also Ctrl-C, before or after the move
        pass


def _left_over(state):
    """What a failed restore really left, read from the disk: (the files that hold the only copy of an old content, a line each)."""
    kept, lines = [], []
    for target, backup, placed, mode, safe in reversed(state):
        if backup:
            where = next((p for p in (backup, safe) if os.path.lexists(p)), None)
            if where:
                kept.append(where)
                lines.append(f"{target} was NOT put back: its old content is in {where}")
        elif placed and os.path.lexists(target):
            lines.append(f"the new file {target} was NOT removed")
    return kept, lines


def publish_all(items):
    """Replace several files as one step. items = [(tmp, target, rules)], every tmp finished and in a folder on the same disk as
    its target. All targets are checked first. Then each old file is moved aside (next to its tmp) and the new one moved in; when
    anything fails (an error, Ctrl-C) every new file is removed and every old file put back, so the set is either all old or
    all new. Raises Refused with the reason; the tmp files stay for the caller to remove. When putting the old state back fails too,
    raises NotRestored: it says which file was not restored and where its old content is kept (best effort: a killed process or a
    power loss can still leave a mix)."""
    for tmp, target, rules in items:
        check_target(target, **rules)
    state = []  # [target, backup or None, placed, old mode, where the backup goes when it cannot be put back]
    try:
        for tmp, target, rules in items:
            backup, mode = None, old_mode(target)
            keep_mode(tmp, target)
            if os.path.lexists(target):
                backup = tmp + ".old"
            safe = os.path.join(os.path.dirname(os.path.abspath(target)), f".{os.path.basename(target)}.{os.urandom(8).hex()}.owfk-old")
            state.append([target, backup, False, mode, safe])  # recorded before the move: Ctrl-C between the two is covered
            if backup:
                os.replace(target, backup)
            os.replace(tmp, target)
            state[-1][2] = True
    except BaseException as e:
        try:
            for target, backup, placed, mode, safe in reversed(state):
                try:
                    if backup:
                        if os.path.lexists(backup):
                            os.replace(backup, target)
                            after_move(target, mode)
                    elif placed:
                        rm(target)
                except BaseException:  # also a second Ctrl-C: go on with the other files, then say what is left
                    if backup and os.path.lexists(backup):
                        _set_aside(backup, safe)
        except BaseException:  # a Ctrl-C between two of the steps above: what is left is read from the disk below
            pass
        kept, failed = _left_over(state)
        reason = f"cannot replace {e.filename or 'a file'}: {e.strerror or e}" if isinstance(e, OSError) else f"stopped by {type(e).__name__}"
        if failed:
            raise NotRestored(f"{reason}; putting the files back as they were FAILED too: {'; '.join(failed)}", kept) from e
        if isinstance(e, OSError):
            raise Refused(f"{reason}; every file was put back as it was")
        raise
    for target, backup, placed, mode, safe in state:
        after_move(target, mode)
        if backup:
            try:
                rm(backup)
            except OSError:
                pass


class Staged:
    """The temporary file of one output. Use as a context manager; call commit() once the content is complete.

        with Staged(out, protect=[input_file], ours=is_my_output, overwrite=args.overwrite, text=True) as st:
            st.file.write(...)
            st.commit()          # not reached when anything above raised: the temporary file is removed, `out` is untouched
    """

    def __init__(self, target, text=False, **rules):
        refuse_dash(target)
        self.target, self.rules, self.done = os.path.abspath(target), rules, False
        check_target(self.target, **rules)  # refuse before creating anything
        base = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(self.target))[:24]
        fd, self.tmp = tempfile.mkstemp(prefix="." + base + ".", suffix=".tmp", dir=os.path.dirname(self.target))
        try:
            self.file = os.fdopen(fd, "w", encoding="utf-8", newline="\n") if text else os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            self.discard()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def finish(self):
        """The content is complete: flush, fsync, close, give the file the usual mode. Does not move it into place."""
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(self.tmp, 0o666 & ~mask)  # mkstemp makes the file private (0600); a normal output gets the usual mode

    def commit(self):
        self.finish()
        self.publish()

    def publish(self):
        """Move the finished (closed) file into place."""
        publish(self.tmp, self.target, **self.rules)
        self.done = True

    def discard(self):
        try:
            rm(self.tmp)
        except OSError:
            pass

    def close(self):
        """Close the file; remove the temporary file unless it was committed."""
        try:
            if not self.file.closed:
                self.file.close()
        finally:
            if not self.done:
                self.discard()


def write_atomic(target, content, **rules):
    """Write bytes (or str, as UTF-8 with LF) to `target` atomically; same rules as Staged."""
    text = isinstance(content, str)
    with Staged(target, text=text, **rules) as st:
        st.file.write(content)
        st.commit()


def copy_atomic(src, target, **rules):
    """Copy the file `src` to `target` atomically (content only; the new file gets the usual mode)."""
    with Staged(target, **rules) as st:
        with open(src, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                st.file.write(block)
        st.commit()
