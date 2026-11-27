"""The existing on-host Spatializer preset library and its validated OSC settings."""
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from ..drivers.spatializer import BeaconStateChanged, SPATIALIZER_CONTROLS


MIX_FIELDS = {key: (address, low, high) for key, (address, low, high) in SPATIALIZER_CONTROLS.items()
              if key != "nature"}
MAX_PRESET_BYTES = 64 * 1024


def mix_value(value, control):
    _, low, high = MIX_FIELDS[control]
    if (type(value) not in (int, float) or not low <= value <= high
            or (control.startswith("solo") and value not in (0, 1))):
        raise ValueError("El preset tiene un valor fuera del rango de Spatializer.")
    return float(value)


def mix_controls(document):
    values = {field: mix_value(document[field], field) for field in ("master", "mix")}
    bands = document["bands"]
    if not isinstance(bands, list) or len(bands) != 13:
        raise ValueError("El preset debe tener las trece bandas del Spatializer.")
    for count, band in enumerate(bands, 1):
        if not isinstance(band, dict):
            raise ValueError("La banda de Spatializer no es válida.")
        for field in ("gain", "az", "dist", "solo", "q"):
            key = f"{field}{count}"
            if key not in MIX_FIELDS:
                continue
            value = band.get(field)
            if field == "q" and (type(value) not in (int, float) or not .01 <= value <= 2):
                # Older UI saves can contain a missing/null width.
                # Preserve the engine's current width for those entries.
                continue
            values[key] = mix_value(value, key)
    return values


def saved_mix(dump):
    values = dump["values"]
    confirmed = {key: mix_value(values.get(address), key) for key, (address, _, _) in MIX_FIELDS.items()}
    bands = [{field: confirmed[f"{field}{band}"] for field in ("gain", "az", "dist", "solo", "q")
              if f"{field}{band}" in confirmed}
             for band in range(1, 14)]
    return {"bands": bands, "master": confirmed["master"], "mix": confirmed["mix"]}


class SpatializerPresets:
    """Read the same JSON library used by the local Spatializer, and save new copies."""

    def __init__(self, directory: Path):
        self.directory = directory

    def entries(self):
        if self.directory.is_symlink():
            return {}
        presets = {}
        try:
            with os.scandir(self.directory) as files:
                for entry in islice(files, 128):
                    if entry.name.startswith(".") or Path(entry.name).suffix != ".json":
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_PRESET_BYTES:
                        presets[sha256(entry.name.encode()).hexdigest()] = Path(entry.path)
        except OSError:
            return {}
        return presets

    def _read(self, path):
        with path.open("rb") as handle:
            payload = handle.read(MAX_PRESET_BYTES + 1)
        if len(payload) > MAX_PRESET_BYTES:
            raise ValueError("El preset supera el tamaño admitido.")
        document = json.loads(payload)
        if not isinstance(document, dict) or not {"master", "mix", "bands"} <= document.keys():
            raise ValueError("El preset de Spatializer está incompleto.")
        return sha256(payload).hexdigest(), mix_controls(document)

    def choices(self):
        choices = []
        for ident, path in sorted(self.entries().items(), key=lambda item: item[1].name.casefold()):
            try:
                version, _ = self._read(path)
            except (OSError, ValueError, KeyError, OverflowError):
                continue
            choices.append({"value": ident + "/" + version, "label": path.stem[:100]})
            if len(choices) == 24:
                break
        return choices

    def load(self, selection):
        ident, version = selection.split("/", 1)
        path = self.entries().get(ident)
        if path is None:
            raise BeaconStateChanged
        observed, values = self._read(path)
        if observed != version:
            raise BeaconStateChanged
        return values

    def save(self, name, dump):
        name = " ".join(name.split())
        if not re.fullmatch(r"[\w -]{1,64}", name) or not self.directory.is_dir() or self.directory.is_symlink():
            raise ValueError("Elegí un nombre de preset con letras, números, espacios o guiones.")
        payload = json.dumps(saved_mix(dump), ensure_ascii=False, indent=2) + "\n"
        target = self.directory / (name + ".json")
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory) as pending:
            pending.write(payload)
            pending.flush()
            os.fsync(pending.fileno())
            try:
                os.link(pending.name, target)
            except FileExistsError as exc:
                raise BeaconStateChanged from exc
