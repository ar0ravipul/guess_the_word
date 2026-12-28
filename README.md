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

The repository includes an Elastic Beanstalk `Procfile` that runs Gunicorn,
production settings, and a `/health` endpoint for environment health checks.
Deploy it to an Elastic Beanstalk **Python** environment; do not use Flask's
development server in production.

Before deploying:

1. Create an ElastiCache Redis OSS cache in a private subnet reachable from the
   Elastic Beanstalk instances. Restrict its security group to the app instances
   and enable in-transit encryption.
2. Configure an HTTPS listener on the environment's load balancer with an ACM
   certificate, and redirect HTTP traffic to HTTPS.
3. Set these environment properties in Elastic Beanstalk. Keep secret values
   out of Git:
   - `FLASK_SECRET_KEY`: a long, random value (for example, generate one with
     `python -c 'import secrets; print(secrets.token_urlsafe(48))'`).
   - `REDIS_URL`: the private TLS endpoint, such as
     `rediss://<user>:<password>@<redis-endpoint>:6379/0`.
   - `NVIDIA_API_KEY`: required for AI-generated solo words and hints.
   - `NVIDIA_MODEL`: optional; defaults to the model listed above.
4. Create a load-balanced Elastic Beanstalk environment using a currently
   supported Python platform. Deploy with the EB CLI (`eb init`, `eb create`,
   then `eb deploy`); for automatic deployments from GitHub, configure a
   CodePipeline.

The application refuses to start in production without `FLASK_SECRET_KEY` and
`REDIS_URL`. Redis stores game sessions server-side and backs shared per-IP rate
limits on AI endpoints. Session cookies are secure, HTTP-only, and same-site;
the application also enables CSRF protection and security response headers.
The Redis health check fails when Redis is unavailable.

Elastic Beanstalk, its load balancer, ElastiCache, and NVIDIA API usage can
incur charges. Review AWS and NVIDIA pricing before deployment. The exact
networking, TLS, scaling, and backup settings must be completed in your AWS
account; repository configuration alone does not provision those resources.

See the [AWS Flask deployment guide](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/create-deploy-python-flask.html)
and [Elastic Beanstalk Procfile guide](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/python-configuration-procfile.html).

## Checks

```sh
python -m pytest
ruff check .
```

GitHub Actions runs tests and Ruff on Python 3.11, 3.12, and 3.13 for pushes
to `main` and pull requests.
