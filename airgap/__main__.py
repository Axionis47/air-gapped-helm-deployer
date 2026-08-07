"""Project CLI and composition root."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .adapters.commands import CommandRunner, ConnectedBundleBuilder, KubernetesTarget
from .adapters.files import DirectoryBundle
from .application import deploy_bundle, prepare_bundle, verify_bundle
from .domain import ARCHITECTURES, BundleError, IMAGE_ROLES, plan_deployment


PROJECT_CHART = Path(__file__).resolve().parents[1] / "helm" / "airgap"


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)

    prepare = operations.add_parser("prepare", help="Package the pinned files and images on a connected host.")
    prepare.add_argument("bundle", type=Path)
    prepare.add_argument("--profile", choices=("fixture", "vllm"), required=True)
    prepare.add_argument("--architecture", choices=ARCHITECTURES, default="amd64")
    prepare.add_argument("--rke2", required=True, help="Directory with the RKE2 release files for the node.")
    prepare.add_argument("--model", required=True, help="Directory with the unpacked model.")
    for role in IMAGE_ROLES:
        prepare.add_argument(f"--{role}", required=True, help="Registry image reference with @sha256 digest.")

    for operation in ("verify", "plan", "deploy"):
        command = operations.add_parser(operation)
        command.add_argument("bundle", type=Path)
        command.add_argument("--manifest-sha256", required=True)
        if operation in ("plan", "deploy"):
            command.add_argument("--registry", required=True)
            command.add_argument("--namespace", default="fde-airgap")
            command.add_argument("--context", required=True)
            command.add_argument("--node", required=True, help="The model node's kubernetes.io/hostname label.")
            command.add_argument("--storage-class", required=True)
            command.add_argument("--model-root", default="/opt/fde-models")
            command.add_argument("--pull-secret", default="")
    return parser.parse_args()


def run(arguments: argparse.Namespace) -> None:
    directory = arguments.bundle.resolve()
    commands = CommandRunner()
    if arguments.operation == "prepare":
        if directory.exists():
            raise BundleError(f"Bundle already exists: {directory}")
        directory.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=directory.parent) as temporary:
            stage = Path(temporary) / "bundle"
            stage.mkdir()
            store = DirectoryBundle(stage)
            builder = ConnectedBundleBuilder(store, PROJECT_CHART, commands)
            digest = prepare_bundle(
                store, builder, profile=arguments.profile, architecture=arguments.architecture, rke2=arguments.rke2,
                model=arguments.model, images={role: getattr(arguments, role) for role in IMAGE_ROLES},
            )
            stage.rename(directory)
        print(f"Manifest SHA-256: {digest}")
        return

    store = DirectoryBundle(directory)
    manifest = verify_bundle(store, arguments.manifest_sha256)
    if arguments.operation == "verify":
        print(f"Verified {len(manifest.files)} artifacts in the {manifest.profile} bundle.")
        return

    plan = plan_deployment(
        manifest, registry=arguments.registry, namespace=arguments.namespace,
        kube_context=arguments.context, node=arguments.node, storage_class=arguments.storage_class,
        model_root=arguments.model_root, pull_secret=arguments.pull_secret,
    )
    if arguments.operation == "plan":
        print(json.dumps(plan.chart_values(), indent=2))
        return

    deploy_bundle(store, KubernetesTarget(directory, commands), plan)
    print(f"Installed and tested the {plan.profile} stack in {plan.namespace}.")


def main() -> int:
    try:
        run(parse_arguments())
    except (OSError, ValueError) as exc:
        print(f"airgap: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
