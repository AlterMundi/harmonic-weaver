"""Bounded, host-local catalog of finished Spatializer stereo files."""
from datetime import datetime
from hashlib import sha256
from itertools import islice
import os
from pathlib import Path
import re
import stat
from threading import Lock

MANAGED_TAKE_LIMIT = 8
MANAGED_TAKE_RESERVE = 192 * 1024**2
TAKE_ID = re.compile(r"[0-9a-f]{32}")


class SpatializerTakes:
    def __init__(self, directory: Path):
        self.directory = directory
        self._metadata = {}
        self._lock = Lock()

    def _file(self, take):
        if not TAKE_ID.fullmatch(take):
            raise FileNotFoundError
        directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(f"{take}.wav", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        finally:
            os.close(directory_fd)
        file = os.fdopen(fd, "rb")
        try:
            status = os.fstat(file.fileno())
            if not stat.S_ISREG(status.st_mode) or not 44 < status.st_size <= MANAGED_TAKE_RESERVE:
                raise FileNotFoundError
            identity = (status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns)
            edition = sha256(repr(identity).encode()).hexdigest()
            return file, status, edition
        except BaseException:
            file.close()
            raise

    @staticmethod
    def _duration(file, size):
        import soundfile

        head = file.read(12)
        if head[:4] != b"RIFF" or head[8:] != b"WAVE" or int.from_bytes(head[4:8], "little") + 8 != size:
            raise ValueError("The WAV header does not match the finished file")
        file.seek(0)
        with soundfile.SoundFile(file, closefd=False) as audio:
            if audio.frames <= 0 or audio.channels != 2 or not 0 < audio.samplerate <= 192000:
                raise ValueError("The WAV is not a finished stereo take")
            duration = audio.frames / audio.samplerate
        file.seek(0)
        return duration

    def _inspect(self, take, edition=None):
        file, status, observed = self._file(take)
        try:
            if edition is not None and edition != observed:
                raise FileNotFoundError
            with self._lock:
                key = (take, observed)
                duration = self._metadata.get(key)
                if duration is None:
                    duration = self._duration(file, status.st_size)
                    if len(self._metadata) >= MANAGED_TAKE_LIMIT:
                        self._metadata.pop(next(iter(self._metadata)))
                    self._metadata[key] = duration
            return file, {
                "id": take, "edition": observed, "size": status.st_size, "duration": round(duration, 2),
                "mtime": status.st_mtime_ns,
                "label": datetime.fromtimestamp(status.st_mtime).strftime("%d/%m/%Y · %H:%M:%S"),
            }
        except BaseException:
            file.close()
            raise

    def entries(self, excluded=""):
        try:
            paths = list(islice(self.directory.iterdir(), MANAGED_TAKE_LIMIT)) if not self.directory.is_symlink() else []
        except OSError:
            return []
        results = []
        for path in paths:
            if path.suffix != ".wav" or path.stem == excluded:
                continue
            try:
                file, details = self._inspect(path.stem)
                file.close()
            except (OSError, RuntimeError, ValueError):
                continue
            results.append(details)
        return [{key: value for key, value in item.items() if key != "mtime"}
                for item in sorted(results, key=lambda item: (item["mtime"], item["id"]), reverse=True)]

    def open(self, take, edition=None):
        return self._inspect(take, edition)
