# SREGym fixture cluster: a short-lived EKS test cluster for SREGym's seeded faults.
# Built and destroyed per run batch (README.md beside the terraform/ folder).
terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

# No region, role, credentials, config files or endpoints here: the caller's
# environment sets the region and the identity (README.md, How it runs).
provider "aws" {
  default_tags {
    tags = {
      project = var.name
      purpose = "sregym-fixture-test-cluster"
    }
  }
}
