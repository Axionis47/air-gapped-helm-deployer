"""Filesystem and artifact handling for bundle preparation and deployment."""

from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory

from ..domain import BundleError, BundleManifest, platform_files


def checksum(path: Path) -> str:
    with path.open("rb") as artifact:
        return file_digest(artifact, "sha256").hexdigest()


class DirectoryBundle:
    def __init__(self, directory: Path):
        self.directory = directory

    def read_manifest(self) -> tuple[object, str]:
        path = self.directory / "manifest.json"
        if path.is_symlink():
            raise BundleError("The bundle manifest must be a regular file.")
        payload = path.read_bytes()
        return json.loads(payload), sha256(payload).hexdigest()

    def write_manifest(self, manifest: BundleManifest) -> str:
        path = self.directory / "manifest.json"
        path.write_text(json.dumps(manifest.document(), indent=2, sort_keys=True) + "\n")
        return checksum(path)

    def artifact_hashes(self) -> dict[str, str]:
        artifacts = {}
        for path in sorted(self.directory.rglob("*")):
            name = path.relative_to(self.directory).as_posix()
            if path.is_symlink() or (not path.is_dir() and not path.is_file()):
                raise BundleError(f"Bundle entry is not a regular file or directory: {name}")
            if path.is_file() and name != "manifest.json":
                artifacts[name] = checksum(path)
        return artifacts

    def copy_platform_and_model(self, rke2: str, model: str, profile: str, architecture: str) -> None:
        source = Path(rke2)
        expected = {}
        for line in (source / f"sha256sum-{architecture}.txt").read_text().splitlines():
            if line.strip():
                digest, name = line.split(maxsplit=1)
                expected[Path(name.lstrip("*")).name] = digest
        for name in platform_files(architecture):
            destination = self.directory / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            origin = source / destination.name
            shutil.copyfile(origin, destination)
            if destination.suffix != ".txt" and checksum(destination) != expected.get(destination.name):
                raise BundleError(f"RKE2 release checksum does not match: {destination.name}")

        model_dir = Path(model)
        required = "answer.txt" if profile == "fixture" else "config.json"
        if not (model_dir / required).is_file():
            raise BundleError(f"The {profile} model directory must contain {required}.")
        with tarfile.open(self.directory / "model.tar", "w") as archive:
            for path in sorted(model_dir.rglob("*")):
                name = path.relative_to(model_dir).as_posix()
                if path.is_symlink() or (not path.is_dir() and not path.is_file()):
                    raise BundleError(f"Model entries must be regular files or directories: {name}")
                archive.add(path, arcname=name, recursive=False)

    def stage_model(self, path: str) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as temporary:
            staged = Path(temporary) / "model"
            staged.mkdir(mode=0o755)
            with tarfile.open(self.directory / "model.tar", "r") as archive:
                members = archive.getmembers()
                if any(not (item.isfile() or item.isdir()) for item in members):
                    raise BundleError("Model archive must contain only regular files and directories.")
                archive.extractall(staged, members=members, filter="data")
            staged.chmod(0o755)
            if destination.exists():
                if destination.is_symlink() or self._tree_hashes(staged) != self._tree_hashes(destination):
                    raise BundleError(f"Existing model files differ from the verified bundle: {destination}")
                return
            staged.rename(destination)

    @staticmethod
    def _tree_hashes(root: Path) -> dict[str, str]:
        hashes = {}
        for path in root.rglob("*"):
            if path.is_symlink() or (not path.is_file() and not path.is_dir()):
                raise BundleError(f"Unexpected model entry: {path}")
            if path.is_file():
                hashes[path.relative_to(root).as_posix()] = checksum(path)
        return hashes
