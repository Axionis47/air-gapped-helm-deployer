terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

resource "aws_vpc" "isolated" {
  cidr_block           = "10.62.0.0/16"
  enable_dns_support   = false
  enable_dns_hostnames = false

  tags = { Name = "fde-airgap" }
}

resource "aws_subnet" "private" {
  vpc_id                  = aws_vpc.isolated.id
  cidr_block              = "10.62.1.0/24"
  map_public_ip_on_launch = false

  tags = { Name = "fde-airgap-private" }
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.isolated.id

  tags = { Name = "fde-airgap-no-default-route" }
}

resource "aws_route_table_association" "private" {
  subnet_id      = aws_subnet.private.id
  route_table_id = aws_route_table.private.id
}

resource "aws_security_group" "node" {
  name        = "fde-airgap-node"
  description = "Private access for offline RKE2 and the registry"
  vpc_id      = aws_vpc.isolated.id
}

resource "aws_vpc_security_group_ingress_rule" "private_management" {
  for_each = toset(["22", "6443"])

  security_group_id = aws_security_group.node.id
  ip_protocol       = "tcp"
  from_port         = tonumber(each.value)
  to_port           = tonumber(each.value)
  cidr_ipv4         = var.private_admin_cidr
}

resource "aws_vpc_security_group_egress_rule" "private_registry" {
  security_group_id = aws_security_group.node.id
  ip_protocol       = "tcp"
  from_port         = var.registry_port
  to_port           = var.registry_port
  cidr_ipv4         = var.private_registry_cidr
}

resource "aws_instance" "node" {
  ami                         = var.ami_id
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.private.id
  associate_public_ip_address = false
  vpc_security_group_ids      = [aws_security_group.node.id]
  key_name                    = var.ssh_key_name

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    encrypted   = true
    volume_size = 80
    volume_type = "gp3"
  }

  tags = { Name = "fde-airgap-rke2" }
}

output "node_private_ip" {
  value = aws_instance.node.private_ip
}
