"""Bounded internal diagnostic: Apple-hosted Framework -> copy -> dlopen -> import.

Run once per App launch using the existing Python terminal. No package installer,
search-path registration, arbitrary native download, or entitlement change occurs.
"""
import ctypes
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import time
import uuid

PACK_ID = "pythonide-native-hosted-probe-cp314-arm64"
MODULE = "pythonide_hosted_probe"
PREFIX = "NativeExtensions/hosted-probe/"
CATALOG = PREFIX + "catalog.json"
MAX_BYTES = 2 * 1024 * 1024
_loaded_images = []  # Deliberately retain loaded code for the interpreter lifetime.


def validate_catalog(value):
    """Accept only this probe's fixed ABI, namespace and three signed files."""
    fixed = {"schema": 1, "assetPackID": PACK_ID, "module": MODULE,
             "pythonVersion": "3.14.10", "abi": "cp314", "architecture": "arm64",
             "minimumOS": "26.4", "expectedValue": 31426}
    if not isinstance(value, dict) or any(value.get(k) != v for k, v in fixed.items()):
        raise ValueError("Incompatible probe catalog")
    version = value.get("libraryVersion")
    if version not in ("1.0.0", "1.0.1"):
        raise ValueError("Unexpected probe version")
    stem = MODULE + "_" + version.replace(".", "_")
    path = PREFIX + "releases/" + version + "/" + stem + ".framework"
    if value.get("framework") != path or value.get("binary") != stem:
        raise ValueError("Framework path does not match the diagnostic namespace")
    if str(PurePosixPath(path)) != path or PurePosixPath(path).is_absolute():
        raise ValueError("Invalid relative path")
    nonce = value.get("identity")
    if not isinstance(nonce, str) or str(uuid.UUID(nonce)) != nonce:
        raise ValueError("Invalid native identity")
    records = value.get("files")
    if not isinstance(records, dict) or set(records) != {stem, "Info.plist", "_CodeSignature/CodeResources"}:
        raise ValueError("Incomplete or unexpected Framework files")
    total = 0
    for record in records.values():
        if not isinstance(record, dict):
            raise ValueError("Invalid file record")
        size, digest = record.get("size"), record.get("sha256")
        if type(size) is not int or not 0 < size <= MAX_BYTES:
            raise ValueError("Invalid file size")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid file digest")
        total += size
    if total > MAX_BYTES:
        raise ValueError("Probe exceeds its size budget")
    return value


def validate_framework(directory, catalog):
    validate_catalog(catalog)
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Framework directory is missing or symbolic")
    actual = set()
    for parent, dirs, files in os.walk(directory, followlinks=False):
        for name in dirs + files:
            if (Path(parent) / name).is_symlink():
                raise ValueError("Symbolic Framework content is not allowed")
        actual.update((Path(parent) / name).relative_to(directory).as_posix() for name in files)
    if actual != set(catalog["files"]):
        raise ValueError("Framework file set is incomplete or changed")
    for relative, record in catalog["files"].items():
        path = directory / relative
        if not path.is_file() or path.stat().st_size != record["size"]:
            raise ValueError("Framework file size mismatch: " + relative)
        if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError("Framework checksum mismatch: " + relative)


def reject_symlinks(base, target):
    """Do not follow existing links inside this experiment's owned namespace."""
    base, target = Path(base), Path(target)
    relative = target.relative_to(base)
    current = base
    for part in (None, *relative.parts):
        if part is not None:
            current /= part
        if current.is_symlink():
            raise ValueError("Symbolic experiment path: " + str(current))


def copy_framework(source, catalog, owned_root):
    validate_framework(source, catalog)
    owned_root = Path(owned_root)
    parent = owned_root / "cp314"
    digest = catalog["files"][catalog["binary"]]["sha256"]
    container = parent / digest
    destination = container / (catalog["binary"] + ".framework")
    reject_symlinks(owned_root, destination)
    if container.exists():
        validate_framework(destination, catalog)
        return destination
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    container.mkdir(mode=0o700)  # Exclusive namespace reservation; never overwrite.
    staging = container / (".staging-" + str(uuid.uuid4()))
    try:
        shutil.copytree(source, staging, symlinks=True)
        validate_framework(staging, catalog)
        staging.rename(destination)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)  # Only our own newly created incomplete copy.
        if not destination.exists():
            container.rmdir()


class Report:
    def __init__(self, root, environment):
        self.root = Path(root)
        reject_symlinks(self.root, self.root / "reports")
        self.directory = self.root / "reports"
        self.value = {"schema": 1, "runID": str(uuid.uuid4()), "environment": environment, "events": []}
        self.path = self.directory / (self.value["runID"] + ".json")
        print("NATIVE_ASSET_PROBE owned_directory=" + str(self.root), flush=True)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)

    def event(self, stage, **values):
        self.value["events"].append({"stage": stage, "time": time.time(), **values})
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(self.value, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)
        print("NATIVE_ASSET_PROBE " + json.dumps({"stage": stage, **values}, sort_keys=True), flush=True)


def load_extension(framework, catalog, report):
    if MODULE in sys.modules:
        raise RuntimeError("Probe module already imported; relaunch App before testing")
    binary = (Path(framework) / catalog["binary"]).resolve()
    report.event("before_dlopen", binary=str(binary))
    image = ctypes.CDLL(str(binary), mode=os.RTLD_NOW | os.RTLD_LOCAL)
    _loaded_images.append(image)
    image.pythonide_hosted_probe_value.argtypes = []
    image.pythonide_hosted_probe_value.restype = ctypes.c_int
    image.pythonide_hosted_probe_identity.argtypes = []
    image.pythonide_hosted_probe_identity.restype = ctypes.c_char_p
    value = image.pythonide_hosted_probe_value()
    identity = image.pythonide_hosted_probe_identity().decode("ascii")
    if value != catalog["expectedValue"] or identity != catalog["identity"]:
        raise RuntimeError("Loaded native identity differs from the downloaded candidate")

    class DlInfo(ctypes.Structure):
        _fields_ = [("fname", ctypes.c_char_p), ("fbase", ctypes.c_void_p),
                    ("sname", ctypes.c_char_p), ("saddr", ctypes.c_void_p)]
    dladdr = ctypes.CDLL(None).dladdr
    dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(DlInfo)]
    dladdr.restype = ctypes.c_int
    info = DlInfo()
    if not dladdr(ctypes.cast(image.pythonide_hosted_probe_value, ctypes.c_void_p), ctypes.byref(info)) or not info.fname:
        raise RuntimeError("Could not identify loaded native image")
    loaded_path = Path(os.fsdecode(info.fname)).resolve()
    if loaded_path != binary:
        raise RuntimeError("dladdr resolved another image: " + str(loaded_path))
    report.event("dlopen_passed", value=value, identity=identity, loadedPath=str(loaded_path))
    loader = importlib.machinery.ExtensionFileLoader(MODULE, str(binary))
    spec = importlib.util.spec_from_file_location(MODULE, str(binary), loader=loader)
    if spec is None:
        raise RuntimeError("CPython could not create an extension specification")
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE] = module
    try:
        loader.exec_module(module)
        if (module.value() != value or module.identity() != identity
                or Path(module.__spec__.origin).resolve() != binary):
            raise RuntimeError("CPython import identity or origin mismatch")
    except BaseException:
        if sys.modules.get(MODULE) is module:
            del sys.modules[MODULE]
        raise
    report.event("cpython_import_passed", python=sys.version, origin=module.__spec__.origin,
                 value=module.value(), identity=module.identity())
    return module


def run():
    if sys.platform != "ios" or sys.version_info[:3] != (3, 14, 10):
        raise RuntimeError("Requires the main iOS App's existing CPython 3.14.10 runtime")
    from objc_util import ObjCClass
    bridge = ObjCClass("PythonIDENativeAssetPackProbe")
    environment = json.loads(str(bridge.begin()))
    if environment.get("status") == "failed":
        raise RuntimeError(json.dumps(environment, sort_keys=True))
    home = Path(environment["home"]).resolve()
    root = home / "Library" / "Application Support" / "NativeAssetPackProbe"
    reject_symlinks(home, root)
    report = Report(root, environment)
    try:
        report.event("download_requested", assetPackID=PACK_ID)
        deadline = time.monotonic() + 120
        while True:
            state = json.loads(str(bridge.snapshot()))
            if state["status"] == "failed":
                raise RuntimeError(json.dumps(state, sort_keys=True))
            if state["status"] == "ready":
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("Download wait exceeded 120 seconds; native task remains safely owned by the App")
            time.sleep(0.1)
        report.event("download_available", **state)

        def resolve(relative):
            result = json.loads(str(bridge.resolvePath_(relative)))
            if result["status"] != "ready":
                raise RuntimeError(json.dumps(result, sort_keys=True))
            return Path(result["path"])

        catalog_path = resolve(CATALOG)
        if catalog_path.stat().st_size > 16384:
            raise ValueError("Catalog exceeds diagnostic budget")
        catalog = validate_catalog(json.loads(catalog_path.read_text(encoding="utf-8")))
        source = resolve(catalog["framework"])  # Request directory, not only binary.
        if source.resolve().is_relative_to(Path(environment["bundlePath"]).resolve()):
            raise RuntimeError("Candidate was embedded in the App; downloaded-code proof is invalid")
        validate_framework(source, catalog)
        report.event("source_verified", source=str(source), catalog=catalog)
        destination = copy_framework(source, catalog, root)
        report.event("copy_verified", destination=str(destination))
        module = load_extension(destination, catalog, report)
        report.event("passed_native_import", report=str(report.path),
                     distributionAcceptance="Requires independent ASC/TestFlight provenance; no App Review conclusion")
        return module
    except BaseException as error:
        report.event("failed", errorType=type(error).__name__, error=str(error))
        raise


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
    elif len(sys.argv) != 1:
        raise SystemExit("No probe overrides are accepted; use python -m _native_asset_pack_probe")
    else:
        run()
