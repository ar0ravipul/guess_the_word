<!-- BEGIN AWS Agent Toolkit rules -->
# AWS Agent Toolkit guidance

This project uses the new AWS experience. These are project-specific notes based on the [AWS starter rules](https://github.com/aws/agent-toolkit-for-aws/blob/main/rules/aws-starter-rules.md); the project instructions take precedence if they conflict.

## Context and guardrails

- Refer to the AWS environment as a "project," its human collaborators as "team members," and the configured Region as the "selected Region." Use "AWS Settings" for project, billing, spend-limit, and team-member management; use the AWS Management Console for resources.
- The default selected Region for AWS resources is `ap-south-1`. Keep all Regional resources and operations there. The AWS MCP endpoint is configured in `us-east-1` because that is the endpoint Region; it is not the deployment Region.
- Do not use CloudFormation StackSets, Lambda@Edge, cross-Region replication, multi-Region KMS keys, or cross-Region Route 53 routing. Use `us-east-1` for WAF or CloudWatch Logs only when a global resource requires it.
- AWS-managed project policies may restrict services. When a service is unavailable, check the project plan and the new-experience supported-services documentation before suggesting advanced activation.
- Human access is managed by AWS. Do not assign roles to team members unless necessary. If a previously working operation suddenly returns AccessDenied, ask about spend-limit status and direct the user to AWS Settings > Billing.
- After creating AWS resources, ask whether the user wants them kept or cleaned up.
- Before AWS work (including AWS coding, operations, and service questions), use the AWS MCP documentation search for `agent_skills`, then retrieve and follow the matching skill. Prefer that current guidance over assumptions.

## Help level

Recorded `help_level`: **LOW**. Execute the requested AWS work and flag security risks; do not ask clarifying questions unless needed to prevent a security vulnerability, and do not suggest alternatives unless asked.

## Project preferences

- Default selected Region: `ap-south-1`.
- `help_level`: `LOW`.
<!-- END AWS Agent Toolkit rules -->
