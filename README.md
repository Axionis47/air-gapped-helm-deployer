# One-Click Air-Gapped Helm Deployer

A platform engineer uses this project to install PostgreSQL, Qdrant, and a local inference endpoint on one disconnected Kubernetes node. The deployer verifies a bundle, stages the model, mirrors digest-pinned images into an internal registry, and installs and tests the Helm release. The CPU fixture profile returns a deterministic completion. The GPU profile runs vLLM against a staged model.

## Why it matters now

Platform teams supporting disconnected sites need reproducible deployments that work without fetching software at runtime. RKE2 publishes air-gap packages, and AWS defines isolated subnets as subnets with no routes outside their VPC. This project gives the operator observable checks for bundle integrity, access to each internal service, and failed public TCP connectivity from a test pod. [RKE2 air-gap installation](https://docs.rke2.io/install/airgap), [AWS subnet types](https://docs.aws.amazon.com/vpc/latest/userguide/configure-subnets.html)

## Laptop checks

From this directory, use Python 3.12 or newer. The tests require no cluster, cloud credentials, image downloads, or Python dependencies.

```sh
python3 -m unittest discover -s tests -v
terraform -chdir=terraform fmt -check
```

The CLI tests build a tiny manifest fixture and confirm that `plan` prints digest-pinned image references. They also substitute a chart and confirm that `deploy` stops before it runs any cluster commands.

## Prepare the bundle on a connected host

Install Python 3.12+, Helm 3, and Skopeo. Download the RKE2 binary archive, full image archive, and checksum file for the node architecture from the same pinned upstream release. Put all three in a directory named `rke2-release`. Use `arm64` for an ARM Linux VM on Apple Silicon or `amd64` for the Terraform EC2 default. Follow RKE2's documented installation procedure for your distribution. [RKE2 release downloads](https://github.com/rancher/rke2/releases), [RKE2 tarball installation](https://docs.rke2.io/install/airgap)

Resolve source image tags to digests once on the preparation host. Keep the resolved references to reproduce this bundle.

```sh
set -o pipefail
pin() {
  image_source="$1"
  image_digest=$(skopeo inspect --raw "docker://$image_source" |
    python3 -c 'import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')
  printf '%s@sha256:%s\n' "${image_source%:*}" "$image_digest"
}

POSTGRES_IMAGE=$(pin docker.io/library/postgres:16-alpine)
QDRANT_IMAGE=$(pin docker.io/qdrant/qdrant:v1.14.1)
TOOLS_IMAGE=$(pin docker.io/library/python:3.12-slim)

python3 -m airgap prepare prepared/bundle \
  --profile fixture --architecture arm64 \
  --rke2 rke2-release --model fixtures/fixture-model \
  --postgres "$POSTGRES_IMAGE" --qdrant "$QDRANT_IMAGE" \
  --llm "$TOOLS_IMAGE" --tools "$TOOLS_IMAGE"
```

The output is `Manifest SHA-256: …`. Transfer that value by a trusted channel and carry the bundle and this project's source into the isolated environment. Each bundle entry has a SHA-256 in the manifest. The archive includes the packaged chart, model files, RKE2 artifacts, and full image manifests and blobs. Use `--profile vllm`, a pinned vLLM OpenAI-compatible image, and a complete local model directory to prepare the GPU profile. The GPU node must already have the driver, container runtime configuration, and Kubernetes device plugin installed from approved offline artifacts. [vLLM container arguments](https://docs.vllm.ai/en/latest/deployment/docker/)

## Install inside the isolated environment

Use one Linux RKE2 node with a CNI that enforces Kubernetes NetworkPolicy, functioning CoreDNS, a local or private persistent StorageClass, and a private TLS registry. Leave public routes absent and configure node-level registry trust and the registry hostname using a private resolver or node host entries. The controller needs Python, Helm, kubectl, and Skopeo available offline. Run the deployer on the model node so the chart can mount the model directory it stages locally.

For AWS, [the Terraform configuration](terraform/main.tf) provides a VPC, isolated subnet, an explicit route table with no gateway route, private security group rules, and a single EC2 node. Run `terraform init` and `terraform plan` from the connected operator environment with the region, prepared Linux AMI, existing key pair, and private registry CIDR. The AWS operator brings the offline-ready AMI and an in-VPC management and registry endpoint. The Linux VM and the EC2 path both use the same workload deployment command.

Install RKE2 from the bundled files following the upstream tarball procedure, with Canal or another policy-enforcing CNI and without a public ingress controller. Configure the private registry CA and credentials on the node before starting the cluster. Restrict node outbound traffic to approved private addresses and disable fallback for any configured public registry mirror. [RKE2 private registry configuration](https://docs.rke2.io/install/private_registry)

Create a dedicated namespace and populate its `postgres-credentials` Secret with the `password` key from your local secret store. If needed, create a pull Secret and pass its name as `--pull-secret`. Supply Skopeo push credentials separately, such as through `skopeo login`. Choose the Kubernetes context, the node's `kubernetes.io/hostname` label, and your StorageClass.

```sh
python3 -m airgap deploy prepared/bundle \
  --manifest-sha256 "$TRUSTED_MANIFEST_SHA256" \
  --registry registry.lab.internal --context offline \
  --namespace fde-airgap --node offline-node --storage-class local-path
```

To preview the image references and model location without reaching a cluster, rerun the same command with `plan` in place of `deploy`.

The Helm test job inserts and reads the PostgreSQL seed row, stores and retrieves a Qdrant vector, and submits a local completion prompt. In the fixture profile, the completion text is `offline ready`. The job also attempts a TCP connection to `1.1.1.1:443` and fails the test if the socket connects. A successful run ends with `Installed and tested the fixture stack in fde-airgap.` Repeat the deployment command to exercise the same release name, verified model directory, and idempotent database and vector seeds.

## Follow one deployment

1. [`airgap/__main__.py`](airgap/__main__.py) parses the CLI and injects the filesystem and command adapters.
2. [`verify_bundle`](airgap/application.py) checks the manifest fingerprint and matches every artifact. [`plan_deployment`](airgap/domain.py) constructs only digest-pinned private image references and validates the target.
3. [`deploy_bundle`](airgap/application.py) checks prerequisites before staging the model, pushing images, and calling Helm via [the command adapter](airgap/adapters/commands.py).
4. The [Helm network policy](helm/airgap/templates/network-policy.yaml) denies ingress and egress by default. It allows the test pod to resolve cluster DNS and connect to the three workload ports. The [test job](helm/airgap/templates/smoke.yaml) exercises those paths.

The manifest fingerprint comes from the preparation host. A changed or missing artifact stops the workflow before Kubernetes or the registry receives a command. The OCI copy preserves the image manifest digest and fails if the registry or transport alters it. Network enforcement also relies on the cluster CNI and the node's isolated network, since image pulls happen at the node boundary. [Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/), [Skopeo copy](https://github.com/containers/skopeo/blob/main/docs/skopeo-copy.1.md)

## Engineering decisions

Verify artifact hashes before deployment. This prevents a changed artifact from reaching the registry or cluster. Pin each image by digest so a later run uses the same image. The fixture tests reject a modified bundle before invoking any deployment command.

## Adjacent use cases

A factory could run a maintenance assistant without public network access. Reuse bundle verification and private deployment. Package the approved model and data services for that site.

## Verification status

The fixture tests verify bundle planning and fail-closed behavior with synthetic artifacts. Helm lint and offline rendering cover both deployment profiles. Terraform format and provider-backed validation cover the infrastructure configuration. A live registry push, RKE2 workload rollout, repeat rollout, Kubernetes network test, AWS apply, and GPU inference require their respective infrastructure.

## Project record

The local implementation was first verified on November 25, 2026. The initial commit uses August 7, 2026 as a retrospective portfolio date.
