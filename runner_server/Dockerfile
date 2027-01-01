FROM ubuntu:noble

RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
    gcc gcc-multilib g++ clang make valgrind time \
    python3 python3-dev libgtest-dev \
    python3-pip python3-venv git curl wget ca-certificates \
    cppcheck pylint && \
    rm -rf /var/lib/apt/lists/*

# typing_extensions first: Ubuntu's copy (pulled in by pylint) can't be uninstalled by pip, and
# pulp now depends on pydantic, which needs a newer one.
# pulp is pinned to production's 3.3.2: it bundles the CBC solver that students' problem.solve()
# uses by default; pulp 4 no longer does, so those exercises failed with "No solver available".
# pandas: available to student code (added upstream in reinvent-fiuba/RPL-3.0-runner#7). Kept on 2.x,
# which is what production gets on Python 3.10; pandas 3 changes copy and string semantics.
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed typing_extensions && \
    pip3 install --no-cache-dir --break-system-packages timeout-decorator flask gunicorn "pulp==3.3.2" "pandas<3" && \
    pip3 install --no-cache-dir --break-system-packages --ignore-installed pydantic

# Install go. Only the two newest Go releases get security fixes: bump this when a new one ships
# (version and checksum from https://go.dev/dl/?mode=json).
ARG GO_VERSION=1.27.5
ARG GO_SHA256=174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91
RUN wget -q https://go.dev/dl/go${GO_VERSION}.linux-amd64.tar.gz && \
    echo "${GO_SHA256}  go${GO_VERSION}.linux-amd64.tar.gz" | sha256sum -c - && \
    tar -xf go${GO_VERSION}.linux-amd64.tar.gz && \
    mv go /usr/lib && \
    rm go${GO_VERSION}.linux-amd64.tar.gz

ENV GOROOT /usr/lib/go
ENV GOCACHE /go/cache
ENV GOPATH /go
ENV PATH $GOPATH/bin:$GOROOT/bin:$PATH

RUN go version

# Create user for main process without root privileges
RUN groupadd -g 2500 runner && \
    useradd -m -u 98989 -g runner -s /bin/bash runner

# Add runner
ADD libs/ /runner-libs/

# Copy libcriterion files
RUN tar -zxvf /runner-libs/c/criterion_rpl_v2.tar.gz -C /runner-libs/c/ && \
    cp -r /runner-libs/c/. /usr && \
    cp -r /runner-libs/python/. /usr && \
    rm -rf /runner-libs/

COPY ["go.mod", "go.sum", "/"]

# Bake testify and its dependencies (go.sum) into the image.
# This used to end with `go clean -cache -modcache`, which deleted what it had just fetched:
# every runner then downloaded them from the internet on its first Go unit-test submission
# (about 20 s, and grading needed outbound internet). /go is handed to the runner user below.
# Then compile an example the way a submission is compiled (go_Makefile), which leaves everything a
# usual exercise needs in Go's build cache.
# Submissions can add to that cache (1777: anybody can create files, only their owner can delete them)
# but not change what is in it. Go can't either: about once a day it deletes what nobody used in 5 days,
# and in a runner older than that the next build had to compile testify again and timed out. Without
# trim.txt here, Go can write its own.
COPY ["go_warmup/", "/tmp/go_warmup/"]
RUN cd / && \
    go mod download && \
    cp go.mod go.sum /tmp/go_warmup/ && \
    cd /tmp/go_warmup && \
    go build main.go && \
    go build -o main && \
    go test -c -o main && \
    cd / && rm -r /tmp/go_warmup && \
    rm -f "$GOCACHE/trim.txt" && \
    find "$GOCACHE" -type d -exec chmod 1777 {} +

# Rust, in the runner user's home but owned by root, like everything the image needs (see leftovers.py).
WORKDIR /home/runner
ENV RUSTUP_HOME=/home/runner/.rustup CARGO_HOME=/home/runner/.cargo

RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- --default-toolchain=1.88.0 -y
ENV PATH="/home/runner/.cargo/bin:${PATH}"

RUN /home/runner/.cargo/bin/rustc --version
RUN curl -LsSf https://get.nexte.st/0.9/linux | tar zxf - --no-same-owner -C ${CARGO_HOME}/bin

COPY ["rust_run_test.rs", "/"]
RUN rustc -O -o /rust_run_test /rust_run_test.rs && rm /rust_run_test.rs

COPY ["nextest.toml", "/"]
RUN mkdir -p /home/runner/.aux_config_cargo
# NEEDED HERE TO AVOID PERMANENT UNDETECTABILITY OF RUST PROJECTS
# if the cargo related toml files are at / cargo will ALWAYS try to compile from there regardless of any parameters or working directory  
COPY ["Cargo.toml", "Cargo.lock", "/home/runner/.aux_config_cargo/"]




COPY ["runners/*.py", "parsers/*.py", "*.py", "/"]
COPY ["makefiles/*_Makefile", "/"]
COPY shared/ /shared/

# What the runner user can write, it owns, and it's deleted after each submission (leftovers.py). Folders
# that it can write have to be listed there.
RUN chown root:root /home/runner /home/runner/.[!.]* && chmod 1777 /home/runner

ENV PYTHONUNBUFFERED=TRUE
# Lets server.py stop every process in the container (limits.py). Never set it anywhere else.
ENV RPL_RUNNER_CONTAINER=1
USER runner

WORKDIR /home/runner
ENTRYPOINT ["gunicorn", "--bind", "0.0.0.0:8000", "--chdir", "/", "--timeout", "60", "--no-control-socket", "server:app"]
