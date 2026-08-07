"""Use cases for preparing, verifying, and installing an offline bundle."""

from typing import Protocol

from .domain import BundleError, BundleManifest, DeploymentPlan, IMAGE_ROLES, ImageDestination, is_sha256


class BundleStore(Protocol):
    def read_manifest(self) -> tuple[object, str]: ...
    def write_manifest(self, manifest: BundleManifest) -> str: ...
    def artifact_hashes(self) -> dict[str, str]: ...
    def stage_model(self, path: str) -> None: ...


class BundleBuilder(Protocol):
    def copy_platform_and_model(self, rke2: str, model: str, profile: str, architecture: str) -> None: ...
    def package_chart(self) -> None: ...
    def export_image(self, role: str, source: str) -> None: ...


class DeploymentTarget(Protocol):
    def check_prerequisites(self, plan: DeploymentPlan) -> None: ...
    def mirror_image(self, image: ImageDestination) -> None: ...
    def install_release(self, plan: DeploymentPlan) -> None: ...
    def test_release(self, plan: DeploymentPlan) -> None: ...


def prepare_bundle(
    store: BundleStore,
    builder: BundleBuilder,
    *,
    profile: str,
    architecture: str,
    rke2: str,
    model: str,
    images: dict[str, str],
) -> str:
    if set(images) != set(IMAGE_ROLES):
        raise BundleError("Provide an image reference for postgres, qdrant, llm, and tools.")
    for role, source in images.items():
        repo, marker, digest = source.rpartition("@sha256:")
        if not marker or "/" not in repo or not is_sha256(digest):
            raise BundleError(f"Pin the source image for {role} to a SHA-256 digest.")
    builder.copy_platform_and_model(rke2, model, profile, architecture)
    builder.package_chart()
    for role, source in images.items():
        builder.export_image(role, source)
    manifest = BundleManifest.parse({
        "version": 1, "profile": profile, "architecture": architecture, "files": store.artifact_hashes(),
    })
    for role, source in images.items():
        if manifest.image_digest(role) != source.rsplit(":", 1)[1]:
            raise BundleError(f"Exported image digest does not match the source for {role}.")
    return store.write_manifest(manifest)


def verify_bundle(store: BundleStore, expected_manifest_hash: str) -> BundleManifest:
    if not is_sha256(expected_manifest_hash):
        raise BundleError("Provide the SHA-256 of the manifest from the preparation host.")
    document, actual_manifest_hash = store.read_manifest()
    if actual_manifest_hash != expected_manifest_hash:
        raise BundleError("Manifest checksum does not match the trusted SHA-256.")
    manifest = BundleManifest.parse(document)
    actual = store.artifact_hashes()
    mismatches = sorted(name for name in manifest.files if actual.get(name) != manifest.files[name])
    extra = sorted(actual.keys() - manifest.files.keys())
    if mismatches or extra:
        raise BundleError(f"Bundle contents differ from the manifest. Missing or changed: {mismatches}. Extra: {extra}.")
    return manifest


def deploy_bundle(store: BundleStore, target: DeploymentTarget, plan: DeploymentPlan) -> None:
    target.check_prerequisites(plan)
    store.stage_model(plan.model_path)
    for image in plan.images:
        target.mirror_image(image)
    target.install_release(plan)
    target.test_release(plan)
