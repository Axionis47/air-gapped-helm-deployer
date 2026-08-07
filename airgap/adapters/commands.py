"""Adapters for Helm, Kubernetes, and OCI registry commands."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .files import DirectoryBundle
from ..domain import BundleError, DeploymentPlan, ImageDestination


RELEASE = "airgap"


class CommandRunner:
    @staticmethod
    def run(*args: str, capture: bool = False) -> str:
        try:
            result = subprocess.run(args, check=True, capture_output=capture, text=True)
        except FileNotFoundError as exc:
            raise BundleError(f"Required executable is unavailable: {args[0]}") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or "").strip()
            raise BundleError(f"{args[0]} {args[1]} failed ({exc.returncode}). {detail}".rstrip()) from exc
        return result.stdout or ""


class ConnectedBundleBuilder:
    def __init__(self, bundle: DirectoryBundle, chart: Path, commands: CommandRunner):
        self.bundle = bundle
        self.chart = chart
        self.commands = commands

    def copy_platform_and_model(self, rke2: str, model: str, profile: str, architecture: str) -> None:
        self.bundle.copy_platform_and_model(rke2, model, profile, architecture)

    def package_chart(self) -> None:
        with TemporaryDirectory(dir=self.bundle.directory) as temporary:
            self.commands.run("helm", "package", str(self.chart), "--destination", temporary)
            packages = list(Path(temporary).glob("*.tgz"))
            if len(packages) != 1:
                raise BundleError("Helm did not produce exactly one chart package.")
            packages[0].replace(self.bundle.directory / "chart.tgz")

    def export_image(self, role: str, source: str) -> None:
        destination = self.bundle.directory / "images" / role
        destination.mkdir(parents=True)
        self.commands.run(
            "skopeo", "copy", "--all", "--preserve-digests",
            f"docker://{source}", f"dir:{destination}",
        )


class KubernetesTarget:
    def __init__(self, directory: Path, commands: CommandRunner):
        self.directory = directory
        self.commands = commands

    def check_prerequisites(self, plan: DeploymentPlan) -> None:
        kubectl = ("kubectl", "--context", plan.kube_context)
        nodes = json.loads(self.commands.run(
            *kubectl, "get", "nodes", "-l", f"kubernetes.io/hostname={plan.node}", "-o", "json",
            capture=True,
        ))["items"]
        if len(nodes) != 1:
            raise BundleError("The model hostname label must select exactly one node.")
        if nodes[0]["status"]["nodeInfo"]["architecture"] != plan.architecture:
            raise BundleError(f"The selected node must use the {plan.architecture} architecture.")
        self.commands.run(*kubectl, "get", "storageclass", plan.storage_class, "-o", "name", capture=True)
        self.commands.run(*kubectl, "get", "namespace", plan.namespace, "-o", "name", capture=True)
        self.commands.run(
            *kubectl, "-n", plan.namespace, "get", "secret", "postgres-credentials",
            "-o", "name", capture=True,
        )
        if plan.pull_secret:
            self.commands.run(
                *kubectl, "-n", plan.namespace, "get", "secret", plan.pull_secret,
                "-o", "name", capture=True,
            )

    def mirror_image(self, image: ImageDestination) -> None:
        self.commands.run(
            "skopeo", "copy", "--all", "--preserve-digests",
            f"dir:{self.directory / 'images' / image.role}",
            f"docker://{image.tagged_reference}",
        )

    def install_release(self, plan: DeploymentPlan) -> None:
        with TemporaryDirectory() as temporary:
            values = Path(temporary) / "values.json"
            values.write_text(json.dumps(plan.chart_values()))
            self.commands.run(
                "helm", "upgrade", "--install", RELEASE, str(self.directory / "chart.tgz"),
                "--kube-context", plan.kube_context, "--namespace", plan.namespace,
                "--values", str(values), "--atomic", "--timeout", "10m",
            )

    def test_release(self, plan: DeploymentPlan) -> None:
        self.commands.run(
            "helm", "test", RELEASE, "--logs", "--timeout", "5m",
            "--kube-context", plan.kube_context, "--namespace", plan.namespace,
        )
