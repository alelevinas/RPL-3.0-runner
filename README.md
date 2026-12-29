# RPL-3.0-runner

The part of RPL that compiles students' code, runs it against the teacher's tests and sends back the
result. It supports C, Python, Go and Rust.

```
RabbitMQ ──▶ worker (celery_app.py, receiver.py)
               │  1. asks the Activities API for the code and the tests
               │  2. sends them to the runner
               │        └─ runner_server/: compiles, runs the tests, returns the result
               └─ 3. sends the result to the Activities API
```

- **The worker** runs outside, and never runs students' code. It sends it to the
  runner in one of two ways:
  - Where it can use Docker, it gives each submission its own container. It keeps some started and paused
    (`prewarmer.py`), so students don't wait.
  - With `RUNNER_POOL_SIZE=0`, as in production on Kubernetes, all submissions go to the runner at
    `URL_RUNNER`.
- **The runner image** (`runner_server/`) has the compilers and the test frameworks: Criterion for C,
  unittest for Python, testing and testify for Go, and cargo-nextest for Rust.

## Set up and test

You need Python 3.13. Docker is only needed for the tests that compile code.

```bash
python3.13 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python -m pytest -m "not integration"
```

[AGENTS.md](AGENTS.md#testing) has the command for the tests that compile and run real code.

## Run

Build the image that runs the code. The first time takes a while:

```bash
docker build --platform linux/amd64 -t rpl-runner ./runner_server
```

The worker has to be in the same Docker network as the containers it starts, so run it in Docker too. The
team's workspace repo starts it together with the queue, the database and the APIs.

| Worker setting | Default | What it is |
| --- | --- | --- |
| `QUEUE_URL` | `amqp://guest:guest@localhost:5672` | RabbitMQ |
| `URL_RPL_BACKEND` | `http://localhost:8080` | The Activities API |
| `API_KEY` | `test_api_key` | Must match `RUNNER_API_KEY` in the Activities API |
| `URL_RUNNER` | `http://runner:8000` | A runner that is always on, used when no started container is free |
| `RUNNER_NETWORK` | `rpl_network` | The Docker network for the containers |
| `RUNNER_POOL_SIZE` | `2` | Containers kept started for each language. `0` to start none |
| `RUNNER_LANGUAGES` | C and Python | JSON with each language and its image |
| `RUNNER_MEM_LIMIT`, `RUNNER_CPU_LIMIT` | `512m`, `500000000` | Limits of each container. The CPU is in billionths of one |

To start containers, the worker needs access to `/var/run/docker.sock`. That gives it control over Docker on
that computer.

## More

[AGENTS.md](AGENTS.md) explains how the code is organized, how to add a language and what to know before
changing it. [TESTING.md](TESTING.md) describes the tests.
