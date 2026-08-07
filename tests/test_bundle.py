import io
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest

from airgap.adapters.files import DirectoryBundle, checksum
from airgap.application import verify_bundle
from airgap.domain import ARTIFACTS, BundleError, BundleManifest, platform_files


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = DirectoryBundle(self.root / "bundle")
        for name in ARTIFACTS + platform_files("arm64"):
            path = self.store.directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"test bytes for {name}\n")
        with tarfile.open(self.store.directory / "model.tar", "w") as archive:
            answer = b"offline ready\n"
            member = tarfile.TarInfo("answer.txt")
            member.size = len(answer)
            archive.addfile(member, io.BytesIO(answer))
        manifest = BundleManifest("fixture", "arm64", self.store.artifact_hashes())
        self.manifest_hash = self.store.write_manifest(manifest)

    def cli(self, operation, *arguments):
        return subprocess.run(
            [sys.executable, "-m", "airgap", operation, str(self.store.directory),
             "--manifest-sha256", self.manifest_hash, *arguments],
            text=True, capture_output=True,
        )

    def test_plan_prints_digest_references_without_cluster_tools(self):
        result = self.cli("plan", "--registry", "registry.lab.internal",
                          "--node", "vm-node", "--storage-class", "local-path", "--context", "test")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("registry.lab.internal/fde-airgap/postgres@sha256:", result.stdout)
        self.assertIn(checksum(self.store.directory / "model.tar"), result.stdout)

    def test_deploy_rejects_tamper_before_running_cluster_commands(self):
        (self.store.directory / "chart.tgz").write_text("substituted\n")
        result = self.cli("deploy", "--registry", "registry.lab.internal",
                          "--node", "vm-node", "--storage-class", "local-path", "--context", "test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing or changed: ['chart.tgz']", result.stderr)

    def test_verification_rejects_missing_and_extra_artifacts(self):
        (self.store.directory / "images" / "tools" / "manifest.json").unlink()
        (self.store.directory / "images" / "postgres" / "unexpected").touch()
        with self.assertRaisesRegex(BundleError, ".*images/tools/manifest.json.*images/postgres/unexpected"):
            verify_bundle(self.store, self.manifest_hash)

    def test_wrong_manifest_fingerprint_is_rejected(self):
        with self.assertRaisesRegex(BundleError, "trusted SHA-256"):
            verify_bundle(self.store, "0" * 64)

    def test_model_staging_is_repeatable_and_detects_changed_files(self):
        destination = self.root / "stage" / "model"
        self.store.stage_model(str(destination))
        self.store.stage_model(str(destination))
        self.assertEqual((destination / "answer.txt").read_text(), "offline ready\n")
        (destination / "answer.txt").write_text("changed")
        with self.assertRaisesRegex(BundleError, "Existing model files differ"):
            self.store.stage_model(str(destination))

    def test_model_staging_rejects_paths_outside_directory(self):
        with tarfile.open(self.store.directory / "model.tar", "w") as archive:
            entry = tarfile.TarInfo("../outside.txt")
            archive.addfile(entry)
        with self.assertRaises(tarfile.OutsideDestinationError):
            self.store.stage_model(str(self.root / "stage" / "model"))
        self.assertFalse((self.root / "stage" / "model").exists())


if __name__ == "__main__":
    unittest.main()
