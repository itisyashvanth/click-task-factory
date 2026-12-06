# Container for running the task factory itself (for judges / CI).
#
# Harbor and the factory start sibling containers through the HOST Docker daemon,
# so the socket is mounted and the project is mounted at the SAME absolute path
# as on the host (bind-mount paths are resolved by the host daemon).
# Use scripts/judge_run.sh, which sets all of this up.
FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git make ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Docker CLI + compose plugin (talk to the host daemon via the mounted socket).
COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker:29-cli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose

COPY requirements.txt /opt/taskfactory/requirements.txt
RUN pip install --no-cache-dir -r /opt/taskfactory/requirements.txt

# Default: re-run from recorded model responses; no credentials needed.
ENV TF_LLM_MODE=replay \
    PYTHONDONTWRITEBYTECODE=1 \
    PY=python
ENTRYPOINT ["make"]
CMD ["validate"]
