# CoPilot's external attack surface runner (#1468): a job API around Nmap and
# ProjectDiscovery's subfinder, dnsx, cdncheck, httpx and tlsx.
#
# Build from this directory:
#   docker build -t ghcr.io/socfortress/copilot-easm:latest easm-runner
#
# Nmap is not in this image and must never be put in it (README.md, "Nmap"). The
# runner refuses to start until the MSSP adds it in a layer of their own
# (nmap-layer.Dockerfile), and the last RUN below fails the build if any part of
# Nmap is found. Upgrading Python means changing PYTHON_IMAGE (tag and digest);
# upgrading a ProjectDiscovery tool, tools.json (README.md, "Upgrading").
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# The tools are downloaded and checked in a stage of their own, so no archive and no
# download step reaches the final image.
FROM ${PYTHON_IMAGE} AS tools
ARG TARGETARCH
COPY tools.json build/install_tools.py /build/
RUN python3 -I /build/install_tools.py --manifest /build/tools.json --arch "${TARGETARCH}" --dest /opt/copilot-easm

FROM ${PYTHON_IMAGE}

# The runner's user. The Nmap layer gives this group, and only it, the copy of Nmap
# that may open raw sockets.
RUN groupadd --system --gid 10001 easm \
    && useradd --system --uid 10001 --gid easm --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin easm

COPY requirements.txt /opt/easm-runner/requirements.txt
RUN python3 -m venv /opt/easm-runner/venv \
    && /opt/easm-runner/venv/bin/pip install --no-cache-dir -r /opt/easm-runner/requirements.txt \
    && /opt/easm-runner/venv/bin/pip uninstall -y pip \
    && install -d -o easm -g easm -m 0700 /work

COPY --from=tools /opt/copilot-easm /opt/copilot-easm
COPY runner /opt/easm-runner/runner

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EASM_WORK_DIR=/work

# Fail the build, not the first job, if the API can't be imported; and fail it if any
# part of Nmap is in the image. CI checks the finished image again from outside.
RUN --mount=type=bind,source=build/check_no_nmap.py,target=/tmp/check_no_nmap.py \
    cd /opt/easm-runner \
    && venv/bin/python -c "import defusedxml, fastapi, uvicorn, runner.main" \
    && for tool in subfinder dnsx cdncheck httpx tlsx; do test -x "/opt/copilot-easm/tools/$tool/$tool"; done \
    && python3 -I /tmp/check_no_nmap.py --root /

USER easm
WORKDIR /opt/easm-runner
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["/opt/easm-runner/venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"]

# One worker on purpose: jobs are tracked in this process's memory.
ENTRYPOINT []
CMD ["/opt/easm-runner/venv/bin/uvicorn", "--factory", "runner.main:create_app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1", "--no-server-header"]
