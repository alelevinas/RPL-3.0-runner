# RPL-3.0-runner (Code Execution)

## What This Is

A high-performance code execution system that uses Celery and RabbitMQ to process student submissions in isolated Docker containers.

## Architecture

1. **Celery Worker (`celery_app.py`):** Consumes `process_submission` tasks from RabbitMQ.
2. **Prewarmer (`prewarmer.py`):** Maintains a pool of pre-started, paused Docker containers to eliminate startup latency.
3. **Receiver (`receiver.py`):** Fetches submission metadata from the Activities API and manages the execution flow.
4. **Runner Server (`runner_server/`):** Flask server + language runners inside Docker containers. Handles compilation and test execution for C, Python, Go, and Rust.

## Key Boundaries

- **Host side** (`celery_app.py`, `receiver.py`, `prewarmer.py`): Python 3.13, communicates with Docker and the Activities API via HTTP.
- **Container side** (`runner_server/`): Ubuntu Noble with gcc, Python, Go, Rust. All `.py` runner files and `*_Makefile` files are copied **flat** to `/` inside the container, which is why imports between them use bare module names (e.g., `from runner import Runner`).

## Supported Languages

| Key | Runner | Test frameworks |
|---|---|---|
| `c_std11` | `runners/c_runner.py` | Criterion v2 (unit), IO |
| `python_3.10` | `runners/python_runner.py` | unittest (unit), IO |
| `go_1.19` | `runners/go_runner.py` | stdlib testing (unit), IO |
| `rust_1.88.0` | `runners/rust_runner.py` | cargo-nextest / JUnit XML (unit), IO |

## Project Structure

```
RPL-3.0-runner/
├── celery_app.py, receiver.py, prewarmer.py, config.py   (host-side worker)
├── runner_server/
│   ├── server.py          Flask entrypoint (gunicorn server:app)
│   ├── executor.py        Orchestrates tar extraction, runner dispatch, result collection
│   ├── runners/           Base Runner class + language-specific subclasses
│   ├── parsers/           go_parser.py, rust_parser.py
│   ├── makefiles/         *_Makefile per language (copied into submission workdir)
│   ├── libs/              Pre-built test framework files (Criterion, JUnit, Python wrappers)
│   └── shared/            Pydantic DTOs + enums (synced from workspace shared/)
└── tests/
    ├── test_executor.py, test_lint.py, test_receiver.py, test_prewarmer.py
    ├── test_celery_app.py, test_limits.py, test_server.py, test_leftovers.py, test_grading_in_image.py
    ├── test_integration.py   Layer 2: executor.process() per language × test type
    └── fixtures/             Source code fixtures used by integration tests
```

## Testing

```bash
python3.13 -m venv venv && venv/bin/pip install -r requirements.txt     # once
venv/bin/python -m pytest -m "not integration"                          # 136 tests in December 2026, seconds
```

If tests fail to load with `No module named 'flask'` or `'docker'`, you are using another Python.

The integration tests compile and run real code. Tests whose compiler is missing are skipped, so on most
computers they prove little. Run them inside the runner's image, as CI does:

```bash
docker build --platform linux/amd64 -t rpl-runner ./runner_server
docker run --rm --platform linux/amd64 --entrypoint bash -v "$PWD:/workspace:ro" -w /workspace rpl-runner \
  -c "pip3 install -q --break-system-packages pytest pytest-mock && python3 -m pytest tests/test_integration.py tests/test_limits.py tests/test_leftovers.py tests/test_grading_in_image.py -p no:cacheprovider"
```

All 51 should pass. To also try the queue, the worker and the APIs, use the workspace repo's `e2e/`
folder: `e2e/smoke.py` submits C, Python, Go and Rust.

For any change to how code runs, try six programs: one that passes, one that fails its tests, one that
doesn't compile, one that never ends, one that uses all the memory it can and one with infinite recursion.
Run them in a container with production's limits (`--cpus 0.3 --memory 800m --memory-swap 800m`), and send a
normal one afterwards: it has to pass too. More is in [TESTING.md](TESTING.md).

## Things to know

- Expected outputs are written without a trailing newline; the runner strips one from the program's.
- Python programs echo each `input()` line, so it is part of the expected output.
- A C `unit_test.c` can `#include "main.c"` or only declare its functions. Try both when you change
  `c_Makefile`.
- Go unit-test activities need a `func main()` in their starting files. Rust files are `main.rs`, or
  `lib.rs` for unit tests, and the worker moves them to `src/`. Python always runs `assignment_main.py`.
- Compiling Go's testify takes about a minute of CPU, so the image comes with it compiled. When you update
  Go or testify, or see `Error en Building. TIMEOUT`, try a unit test in a new container with
  `--cpus 0.3 --memory 800m`. The first one should take under 10 seconds.
- Submissions run one after the other as the server's own user. What the image needs belongs to root, and
  whatever that user owns is deleted after each one (`leftovers.py`). A new folder that it can write has to
  be in `WRITABLE_FOLDERS`; a test in the image checks it.
- The static analysis is part of what the student sees and quotes the code. `files_to_lint()` leaves out the
  tests and the hidden files.
- When it's the server that failed (a full disk, no processes left), raise `GraderError` or let the error go
  up. The server answers 500 and the worker tries again. A `RunnerError` is the student's result.
- In C unit tests `exit(0)` is a failed assertion (`libs/c/rpl_exit_guard.c`).
- Don't limit processes with `RLIMIT_NPROC`: it counts the same user's in every container of the computer.
- Every submission has to end with a result the API accepts; with any other it stays in "processing".
  When grading itself fails, `celery_app.py` tries again and then saves an error as the result.
- A student's program gets 200 MB less than the container, up to 600 MB (`runners/limits.py`). If the
  container itself runs out, the kernel kills the runner and that submission's result is lost.
- The static analysis (`lint()`) goes after the program's log in the result, in the room that is left. The
  outputs of IO tests are read from the whole log, never from the shortened text.
- All the steps of a submission share 50 seconds (`TOTAL_TIMEOUT`), because gunicorn drops it at 60. IO
  tests run one at a time.
- Start commands with `Runner.start()` and wait for them with `exec_cmd()`: that's what applies the limits
  and stops whatever the program leaves running.
- A job is acknowledged only after it's graded, so it can be delivered twice. Skip a submission that is
  already graded.
- `shared/` is copied here twice, in `shared/` and `runner_server/shared/`, and also in the API's repo.
  Keep the copies in step.

## Adding a language

Add `<lang>_runner.py` in `runners/`, `<lang>_Makefile` in `makefiles/`, an entry in `custom_runners` in
`executor.py`, fixtures in `tests/fixtures/<lang>/`, and IO and unit classes in `test_integration.py`.
The API has to accept the language too.

## Merging

Merging into `main` of `reinvent-fiuba/RPL-3.0-runner` deploys to production at once. Never merge without
a maintainer's explicit OK.
