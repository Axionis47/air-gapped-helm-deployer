"""Bundle contracts and deployment planning with no infrastructure dependencies."""

from dataclasses import dataclass
import re


IMAGE_ROLES = ("postgres", "qdrant", "llm", "tools")
SHA256 = re.compile(r"[a-f0-9]{64}")
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DNS_NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
REGISTRY = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?")
ARCHITECTURES = ("amd64", "arm64")
ARTIFACTS = (
    "chart.tgz",
    "model.tar",
    *(f"images/{role}/manifest.json" for role in IMAGE_ROLES),
)


class BundleError(ValueError):
    """The bundle or requested deployment fails a validation rule."""


def is_sha256(value: object) -> bool:
    return isinstance(value, str) and bool(SHA256.fullmatch(value))


def platform_files(architecture: str) -> tuple[str, ...]:
    return (
        f"rke2/rke2.linux-{architecture}.tar.gz",
        f"rke2/rke2-images.linux-{architecture}.tar.zst",
        f"rke2/sha256sum-{architecture}.txt",
    )


@dataclass(frozen=True)
class BundleManifest:
    profile: str
    architecture: str
    files: dict[str, str]

    @classmethod
    def parse(cls, document: object) -> "BundleManifest":
        if not isinstance(document, dict) or set(document) != {"version", "profile", "architecture", "files"}:
            raise BundleError("Manifest must contain version, profile, architecture, and files.")
        if type(document["version"]) is not int or document["version"] != 1:
            raise BundleError("Unsupported bundle format.")
        profile = document["profile"]
        if profile not in ("fixture", "vllm"):
            raise BundleError("Profile must be fixture or vllm.")
        architecture = document["architecture"]
        if architecture not in ARCHITECTURES:
            raise BundleError("Architecture must be amd64 or arm64.")
        required = set(ARTIFACTS + platform_files(architecture))
        files = document["files"]
        if not isinstance(files, dict) or not required <= set(files):
            raise BundleError("Manifest is missing required artifacts.")
        for name, digest in files.items():
            parts = name.split("/")
            is_image_blob = (
                len(parts) == 3 and parts[0] == "images"
                and parts[1] in IMAGE_ROLES
                and bool(re.fullmatch(r"[a-zA-Z0-9._-]+", parts[2]))
                and parts[2] not in (".", "..")
            )
            if name not in required and not is_image_blob:
                raise BundleError(f"Unrecognized artifact path: {name}")
            if not is_sha256(digest):
                raise BundleError(f"Invalid SHA-256 for {name}")
        return cls(profile, architecture, dict(files))

    def image_digest(self, role: str) -> str:
        return self.files[f"images/{role}/manifest.json"]

    def document(self) -> dict:
        return {"version": 1, "profile": self.profile, "architecture": self.architecture, "files": self.files}


@dataclass(frozen=True)
class ImageDestination:
    role: str
    repository: str
    digest: str

    @property
    def tagged_reference(self) -> str:
        return f"{self.repository}:sha256-{self.digest}"

    @property
    def pinned_reference(self) -> str:
        return f"{self.repository}@sha256:{self.digest}"


@dataclass(frozen=True)
class DeploymentPlan:
    namespace: str
    kube_context: str
    node: str
    storage_class: str
    model_path: str
    profile: str
    architecture: str
    images: tuple[ImageDestination, ...]
    pull_secret: str

    def chart_values(self) -> dict:
        return {
            "profile": self.profile,
            "images": {image.role: image.pinned_reference for image in self.images},
            "nodeHostname": self.node,
            "storageClass": self.storage_class,
            "modelHostPath": self.model_path,
            "imagePullSecret": self.pull_secret,
        }


def plan_deployment(
    manifest: BundleManifest,
    *,
    registry: str,
    namespace: str,
    kube_context: str,
    node: str,
    storage_class: str,
    model_root: str,
    pull_secret: str = "",
) -> DeploymentPlan:
    if not REGISTRY.fullmatch(registry) or not any(char in registry for char in ".:"):
        raise BundleError("Provide the private registry hostname, with an optional port.")
    if not DNS_LABEL.fullmatch(namespace) or namespace in ("default", "kube-system", "kube-public", "kube-node-lease"):
        raise BundleError("Use a dedicated project namespace.")
    if not kube_context.strip():
        raise BundleError("Select a Kubernetes context.")
    if not DNS_NAME.fullmatch(node) or not DNS_NAME.fullmatch(storage_class):
        raise BundleError("Provide the node hostname label and StorageClass name.")
    if pull_secret and not DNS_NAME.fullmatch(pull_secret):
        raise BundleError("The image pull Secret name is invalid.")
    if not model_root.startswith("/") or model_root == "/" or any(part in ("", ".", "..") for part in model_root.split("/")[1:]):
        raise BundleError("Use a normalized absolute model directory on the Kubernetes node.")

    return DeploymentPlan(
        namespace,
        kube_context,
        node,
        storage_class,
        f"{model_root}/{manifest.files['model.tar']}",
        manifest.profile,
        manifest.architecture,
        tuple(
            ImageDestination(role, f"{registry}/fde-airgap/{role}", manifest.image_digest(role))
            for role in IMAGE_ROLES
        ),
        pull_secret,
    )
