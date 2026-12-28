# Word Duel

A Flask word-guessing game with pass-and-play and AI-powered solo modes.

## Run locally

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
flask --app app run --debug
```

Open http://127.0.0.1:5000. For solo play, set `NVIDIA_API_KEY` in a local
`.env` file. `NVIDIA_MODEL` is optional and defaults to
`nvidia/nemotron-3.5-super-vl-120b-a12b`.

Solo mode requests a fresh word from NVIDIA and avoids the last 20 words in
that browser session. Easy words have 3-5 letters, Medium 6-7, and Hard 8-9.
If NVIDIA cannot provide a new word, the game shows an error rather than using
a built-in word list. If an AI hint is unavailable, the game uses a
repeat-letter hint. An HTTP 410 from NVIDIA means the selected model is not
available for that request; set `NVIDIA_MODEL` to an available model from the
[NVIDIA NIM model list](https://docs.api.nvidia.com/nim/reference/llm-apis).

## Production deployment on AWS Elastic Beanstalk

The [CloudFormation template](cloudformation/production.yml) provisions a VPC,
an internet-facing Elastic Beanstalk environment, a TLS-enabled and
private ElastiCache Redis replication group, and Secrets Manager references.
It creates the environment with a sample app; deploy this repository to it
with the EB CLI after the stack finishes.

### Before creating the stack

1. In the AWS region where you will deploy, request and validate an ACM
   certificate for your application domain (for example, `game.example.com`).
2. In Secrets Manager, create a secret containing only your NVIDIA API key,
   using the default AWS-managed encryption key. Copy its ARN; do not put the
   key in Git or in this README. If you choose a customer-managed KMS key,
   grant the instance role `kms:Decrypt` for that key.
3. Identify a currently supported Elastic Beanstalk Python solution stack name
   in that region. Use a platform version released on or after March 26, 2025,
   which supports Secrets Manager environment variables.

### Create the infrastructure

1. In the AWS CloudFormation console, create a stack and upload
   `cloudformation/production.yml`.
2. Supply the parameters: Python solution stack name, application domain, matching
   ACM certificate ARN, and NVIDIA API key secret ARN. The application,
   environment, EC2 instance, and Redis node parameters have defaults that
   can be adjusted.
3. Acknowledge the IAM resource creation and create the stack. The template
   generates the Flask signing key and Redis auth token in Secrets Manager;
   it does not output secret values.
4. After the stack reaches `CREATE_COMPLETE`, create a DNS CNAME from your
   application domain to the stack's `EnvironmentEndpoint` output.

### Deploy the application

From this repository directory, with the AWS CLI/EB CLI configured locally,
replace the placeholders with the stack's outputs and your AWS region:

```sh
eb init --region YOUR_AWS_REGION
eb use YOUR_ENVIRONMENT_NAME
eb deploy
```

During `eb init`, select the existing application named by the stack's
`ApplicationName` output. `eb use` takes the stack's `EnvironmentName` output.
The environment serves a sample app until `eb deploy` publishes this project.
The deployed app configures `/health` and redirects HTTP requests to HTTPS.

The template's instance role can read only the configured application secrets.
The NVIDIA API key, Flask key, and Redis URL are exposed to the app as
Elastic Beanstalk environment secrets; do not add their values to source files.
If you rotate a secret, refresh/restart the environment so Elastic Beanstalk
loads the new value. `NVIDIA_MODEL` can optionally be set as a non-secret
environment property; otherwise the default listed above is used.
The app instances use public subnets so they can reach the NVIDIA API without a
NAT gateway; their security group only permits inbound web traffic from the
load balancer. Redis remains in private subnets.

Elastic Beanstalk, its load balancer, two Redis nodes, Secrets Manager, and
NVIDIA API usage can incur charges. The stack starts at least one EC2 instance
and creates production Redis with automatic failover. Review AWS and NVIDIA
pricing before creating it. Deleting the stack removes its application
infrastructure; review retained or scheduled-for-deletion secrets and any
backups separately.

The template creates network resources and IAM roles, so the deploying AWS
identity must be allowed to create those resources. The ACM certificate and
NVIDIA API secret must already exist in the same region.

See the [AWS Flask deployment guide](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/create-deploy-python-flask.html)
and [Elastic Beanstalk secret environment variables guide](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/AWSHowTo.secrets.env-vars.html).

## Checks

```sh
python -m pytest
ruff check .
```

GitHub Actions runs tests and Ruff on Python 3.11, 3.12, and 3.13 for pushes
to `main` and pull requests.
