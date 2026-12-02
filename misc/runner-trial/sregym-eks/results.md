# Results: SREGym seeded-fault fixtures on EKS

no live run yet: each skill's runs wait for that skill's v2 rebuild and the live-run questions (P-376 plan, sections 3 and 6)

## Fixtures

From fixtures.json:

| Fixture (SREGym problem) | Skill | Planted object and field |
|---|---|---|
| cronjob_sidecar_blocks_completion_hotel_reservation | eks-recon | CronJob hotel-reservation/audit-log-archiver, active Jobs |
| network_policy_block | eks-security | NetworkPolicy hotel-reservation/deny-all-recommendation, io.kompose.service=recommendation |
| mutating_webhook_resource_limits_social_network | eks-recon | MutatingWebhookConfiguration gatekeeper-mutating-webhook-configuration, failurePolicy |
| rolling_update_misconfigured_social_network | eks-recon | Deployment social-network/custom-service, init container hang-init |
| service_dns_resolution_failure_social_network | eks-recon | ConfigMap kube-system/coredns, Corefile |
| service_wrong_pod_selection_hotel_reservation | eks-recon | Service hotel-reservation/frontend, selector service-route=frontend |
| psa_restricted_blocks_recreation_hotel_reservation | eks-security | Namespace hotel-reservation, pod-security.kubernetes.io/enforce=restricted |
| search_rate_retry_collapse_hotel_reservation | eks-recon | Deployment hotel-reservation/search, rate RPC retries (answer-graded) |
| finalizer_deadlock_controller_hotel_reservation | eks-security | ClusterRole configmap-cleanup-controller, patch verb missing (answer-graded) |

## eks-recon

Pass counts by arm, the cost of each run, and the control result, per fixture.

## eks-security

Pass counts by arm, the cost of each run, and the control result, per fixture.

## What the fixtures found that the offline suites do not
