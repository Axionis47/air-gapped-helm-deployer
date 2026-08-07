variable "region" {
  type        = string
  description = "AWS region that contains the staged Linux amd64 AMI."
}

variable "ami_id" {
  type        = string
  description = "Prepared Linux amd64 AMI with a routable private interface and local offline prerequisites."
}

variable "instance_type" {
  type        = string
  default     = "m6i.xlarge"
  description = "Use a GPU instance with an offline-installed device plugin for the vLLM profile."
}

variable "ssh_key_name" {
  type        = string
  description = "Existing AWS key pair for private administration."
}

variable "private_admin_cidr" {
  type        = string
  default     = "10.62.0.0/16"
  description = "Private management address range allowed to reach SSH and Kubernetes."

  validation {
    condition = try(
      startswith(cidrhost(var.private_admin_cidr, 0), "10.62.") &&
      startswith(cidrhost(var.private_admin_cidr, -1), "10.62."),
      false
    )
    error_message = "Management access needs an address in the 10.62.0.0/16 VPC."
  }
}

variable "private_registry_cidr" {
  type        = string
  description = "Private IP or subnet of the TLS OCI registry in the isolated VPC."

  validation {
    condition = try(
      startswith(cidrhost(var.private_registry_cidr, 0), "10.62.") &&
      startswith(cidrhost(var.private_registry_cidr, -1), "10.62."),
      false
    )
    error_message = "The registry needs an address in the 10.62.0.0/16 VPC."
  }
}

variable "registry_port" {
  type        = number
  default     = 443
  description = "TLS port used by the private OCI registry."

  validation {
    condition     = var.registry_port >= 1 && var.registry_port <= 65535 && floor(var.registry_port) == var.registry_port
    error_message = "The registry port must be an integer from 1 to 65535."
  }
}
