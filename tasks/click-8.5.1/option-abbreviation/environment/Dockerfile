# Environment for a task generated from pallets/click at 8.5.1.
# Builds the UNMODIFIED upstream repository at the recorded commit.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates less \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Fetch exactly the base commit from upstream (no local files are copied in).
RUN git init -q /app \
    && git -C /app remote add origin https://github.com/pallets/click.git \
    && git -C /app fetch -q --depth 1 origin cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 \
    && git -C /app checkout -q --detach FETCH_HEAD \
    && test "$(git -C /app rev-parse HEAD)" = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"

# Install the project and its test runner now, so tests never need the network.
RUN pip install --no-cache-dir -e /app "pytest==8.4.1"

# click's own pinned lint/type/complexity tools: the verifier reports the
# maintainability of a solution next to the reward (they never change the reward).
RUN pip install --no-cache-dir "ruff==0.15.9" "mypy==1.20.0" "radon==6.0.1"

# Mark the pristine tree so tooling can confirm nothing was modified at build time.
RUN git -C /app config user.email "factory@localhost" \
    && git -C /app config user.name "task-factory" \
    && test -z "$(git -C /app status --porcelain)"
