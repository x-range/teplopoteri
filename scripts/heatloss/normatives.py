import hashlib
import json
from pathlib import Path

from .dimensioning import load_dimension_rules
from .paths import DATA_DIR
from .repository import NormativeRepository


class NormativeError(ValueError):
    pass


def _load(name):
    path = DATA_DIR / name
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_checksums():
    checksum_path = DATA_DIR / "checksums.json"
    if not checksum_path.exists():
        raise NormativeError("Отсутствует data/normatives/checksums.json")
    with checksum_path.open(encoding="utf-8") as handle:
        expected = json.load(handle)["files"]
    for name, wanted in expected.items():
        path = DATA_DIR / name
        if not path.is_file():
            raise NormativeError("Отсутствует нормативный файл: {}".format(name))
        actual = _sha256(path)
        if actual != wanted:
            raise NormativeError("Контрольная сумма {} не совпадает; нормативные данные изменены".format(name))


def load_normatives(verify=True):
    if verify:
        verify_checksums()
    surface = _load("surface-coefficients.json")
    air = _load("air-properties.json")
    manifest = _load("manifest.json")
    repository = NormativeRepository()
    for row in surface["internal"]:
        row["alpha_w_m2k"] = repository.get_value("SP50-2024", "T4", row["id"], "alpha_w_m2k")["value"]
    for row in surface["external"]:
        row["alpha_w_m2k"] = repository.get_value("SP50-2024", "T6", row["id"], "alpha_w_m2k")["value"]
    internal = {row["id"]: row for row in surface["internal"]}
    external = {row["id"]: row for row in surface["external"]}
    if len(internal) != len(surface["internal"]) or len(external) != len(surface["external"]):
        raise NormativeError("Дублируются идентификаторы поверхностных коэффициентов")
    for value in (air["specific_heat_kj_kgk"], air["hour_conversion_w"], air["density_numerator"]):
        if value <= 0:
            raise NormativeError("Нормативные свойства воздуха должны быть положительными")
    return {
        "surface": surface,
        "air": air,
        "manifest": manifest,
        "internal": internal,
        "external": external,
        "dimensioning_rules": load_dimension_rules(),
    }
