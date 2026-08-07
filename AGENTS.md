# One-Click Air-Gapped Helm Deployer

Build a repeatable Terraform and Helm deployment for a database, vector store, and LLM inside an isolated VPC.

- Provide one deployment entry point and document the prerequisites for the connected preparation phase and offline installation phase.
- Include pinned charts, image digests, model artifacts, and a verifiable manifest in the offline bundle. Deploy from local artifacts or a private mirror.
- Apply private networking and default-deny egress. Explicitly allow required internal traffic and document the network enforcement prerequisites.
- Verify a second deployment is repeatable, workloads can reach their declared dependencies, and public egress fails from the deployed workloads.

## Required architecture

Use hexagonal architecture (ports and adapters). Keep policy in the domain and coordinate use cases in the application. Keep external I/O in adapters. Dependencies point toward the domain.

Keep Terraform network modules, the Helm workload chart, and offline bundle tooling in distinct directories. In the deployment tooling, keep manifest validation and deployment planning independent of filesystem, Terraform, Helm, and cluster calls.

## Test data

Use a pinned RKE2 air-gap image archive and checksums, the project chart and workload artifacts, and a tiny seed with one database row, one vector, and one inference prompt. Keep a fixture manifest with a missing or altered artifact for validation checks. [RKE2 air-gap artifacts](https://docs.rke2.io/install/airgap)

## Repository demos

Use synthetic fixtures. Keep credentials and customer data out of version control. Record which checks ran and which integrations require a live environment.
