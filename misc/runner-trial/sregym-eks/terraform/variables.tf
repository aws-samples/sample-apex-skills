variable "name" {
  description = "Name of the cluster and prefix of every resource."
  type        = string
  default     = "sregym-eks"
}

variable "kubernetes_version" {
  description = "EKS Kubernetes version; null takes the EKS default version at create time."
  type        = string
  default     = null
}

variable "vpc_cidr" {
  description = "CIDR block of the test VPC."
  type        = string
  default     = "10.76.0.0/16"
}
