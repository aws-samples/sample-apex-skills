variable "name" {
  description = "Name of the cluster and prefix of every resource."
  type        = string
  default     = "sregym-eks"
}

variable "vpc_cidr" {
  description = "CIDR block of the test VPC."
  type        = string
  default     = "10.76.0.0/16"
}
