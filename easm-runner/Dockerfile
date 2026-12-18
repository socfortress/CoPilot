# CoPilot's external attack surface runner (#1468): a job API around Nmap and
# ProjectDiscovery's subfinder, dnsx, cdncheck, httpx and tlsx.
#
# Build from the repository's root:
#   # Nmap 7.993 built from nmap.org's source (the published image)
#   docker build -t ghcr.io/socfortress/copilot-easm:latest easm-runner
#
#   # Debian 13's Nmap package (7.95) instead
#   docker build --target debian -t copilot-easm:debian easm-runner
#
# Upgrading Python means changing PYTHON_IMAGE (tag and digest); a ProjectDiscovery
# tool, tools.json; Nmap, NMAP_VERSION and NMAP_SHA256 below (README.md, "Upgrading").
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
# Nmap from nmap.org's source. A new version needs its own SHA-256, from
# https://nmap.org/dist/sigs/nmap-<version>.tar.bz2.digest.txt, and a place in
# TESTED_NMAP_VERSIONS (runner/toolchain.py; tests/test_build.py checks both).
ARG NMAP_VERSION=7.993
ARG NMAP_SHA256=270e55f04915bfcecb5db8feb959d4c5ba86a48c094520a4f1c07571e1c79c59

# The tools are downloaded and checked in a stage of their own, so no archive and no
# download step reaches the final image.
FROM ${PYTHON_IMAGE} AS tools
ARG TARGETARCH
COPY tools.json build/install_tools.py /build/
RUN python3 -I /build/install_tools.py --manifest /build/tools.json --arch "${TARGETARCH}" --dest /opt/copilot-easm

# --- Nmap from nmap.org's source ---------------------------------------------------
# Built on the runner's own base image, so it links against exactly the libraries it
# runs with. Only the program, its data files and the documents below reach the image.
FROM ${PYTHON_IMAGE} AS nmap-build
ARG NMAP_VERSION
ARG NMAP_SHA256
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential bzip2 ca-certificates curl libpcap-dev libpcre2-dev libssh2-1-dev libssl-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
# Nmap's licence, the licences of the libraries it bundles and the exact source it was
# built from go to /usr/local/share/doc/nmap in the image, with how it was built.
RUN curl -fsSLo "nmap-${NMAP_VERSION}.tar.bz2" "https://nmap.org/dist/nmap-${NMAP_VERSION}.tar.bz2" \
    && echo "${NMAP_SHA256}  nmap-${NMAP_VERSION}.tar.bz2" | sha256sum -c - \
    && tar -xjf "nmap-${NMAP_VERSION}.tar.bz2" \
    && cd "nmap-${NMAP_VERSION}" \
    && configure_options="--prefix=/usr/local --without-zenmap --without-ndiff --without-ncat --without-nping" \
    && ./configure ${configure_options} \
    && make -j"$(nproc)" \
    && make install \
    && install -d -m 0755 /out/doc \
    && install -m 0644 LICENSE docs/3rd-party-licenses.txt "/src/nmap-${NMAP_VERSION}.tar.bz2" /out/doc/ \
    && cp -R docs/licenses /out/doc/licenses \
    && chmod -R u=rwX,go=rX /out/doc/licenses \
    && printf '%s\n' \
        "Nmap ${NMAP_VERSION}, built from nmap-${NMAP_VERSION}.tar.bz2 (in this directory, SHA-256 ${NMAP_SHA256})" \
        "from https://nmap.org/dist/, with:" \
        "" \
        "    ./configure ${configure_options}" \
        "    make" \
        "    make install" \
        "" \
        "Only /usr/local/bin/nmap and /usr/local/share/nmap were kept, and" \
        "/usr/local/libexec/copilot-easm/nmap-raw is a copy of /usr/local/bin/nmap. Nmap's licence" \
        "is LICENSE; the libraries it bundles are listed in 3rd-party-licenses.txt, with their" \
        "licences in licenses/." \
        "The image's Dockerfile: https://github.com/socfortress/CoPilot/blob/main/easm-runner/Dockerfile" \
        > /out/doc/BUILD.txt

# --- The runner, without Nmap ------------------------------------------------------
FROM ${PYTHON_IMAGE} AS base

# The runner's user. Only this group may run the copy of Nmap that opens raw sockets.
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

# Fail the build, not the first job, if the API can't be imported or a tool is missing.
RUN cd /opt/easm-runner \
    && venv/bin/python -c "import defusedxml, fastapi, uvicorn, runner.main" \
    && for tool in subfinder dnsx cdncheck httpx tlsx; do test -x "/opt/copilot-easm/tools/$tool/$tool"; done

USER easm
WORKDIR /opt/easm-runner
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["/opt/easm-runner/venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"]

# One worker on purpose: jobs are tracked in this process's memory.
ENTRYPOINT []
CMD ["/opt/easm-runner/venv/bin/uvicorn", "--factory", "runner.main:create_app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1", "--no-server-header"]

# Both targets below give the runner two copies of Nmap (README.md, "Nmap"): a plain
# `nmap` for version detection and scripts, which run without privileges, and a copy at
# /usr/local/libexec/copilot-easm/nmap-raw carrying only the cap_net_raw file capability,
# for the SYN and UDP scans. Only the runner's group may run that copy. Never give Nmap
# cap_net_admin (it then won't start in a container without it) or the setuid bit. The
# capability is checked as the runner reads it at startup, and setcap is removed again
# in the same step.

# --- Debian 13's Nmap package instead (docker build --target debian) --------------
FROM base AS debian
USER root
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libcap2-bin nmap \
    && install -d -o root -g root -m 0755 /usr/local/libexec/copilot-easm \
    && install -o root -g easm -m 0750 /usr/bin/nmap /usr/local/libexec/copilot-easm/nmap-raw \
    && setcap cap_net_raw+eip /usr/local/libexec/copilot-easm/nmap-raw \
    && getcap /usr/local/libexec/copilot-easm/nmap-raw \
    && venv/bin/python -c "import sys; from runner.settings import NMAP_RAW; from runner.toolchain import carries_net_raw; sys.exit(0 if carries_net_raw(NMAP_RAW) else 'nmap-raw lacks cap_net_raw+eip')" \
    && /usr/bin/nmap --version \
    && apt-get purge -y libcap2-bin \
    && rm -rf /var/lib/apt/lists/*
USER easm

# --- Nmap from source: the published image (the default target) ------------------
FROM base AS source
ARG NMAP_VERSION
USER root
COPY --from=nmap-build /usr/local/bin/nmap /usr/local/bin/nmap
COPY --from=nmap-build /usr/local/share/nmap /usr/local/share/nmap
COPY --from=nmap-build /out/doc /usr/local/share/doc/nmap
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        libcap2-bin libpcap0.8t64 libpcre2-8-0 libssh2-1t64 libssl3t64 zlib1g \
    && if ldd /usr/local/bin/nmap | grep -q "not found"; then ldd /usr/local/bin/nmap; exit 1; fi \
    && test "$(/usr/local/bin/nmap --version | awk 'NR == 1 { print $3 }')" = "${NMAP_VERSION}" \
    && test -s /usr/local/share/doc/nmap/LICENSE \
    && test -s "/usr/local/share/doc/nmap/nmap-${NMAP_VERSION}.tar.bz2" \
    && install -d -o root -g root -m 0755 /usr/local/libexec/copilot-easm \
    && install -o root -g easm -m 0750 /usr/local/bin/nmap /usr/local/libexec/copilot-easm/nmap-raw \
    && setcap cap_net_raw+eip /usr/local/libexec/copilot-easm/nmap-raw \
    && getcap /usr/local/libexec/copilot-easm/nmap-raw \
    && venv/bin/python -c "import sys; from runner.settings import NMAP_RAW; from runner.toolchain import carries_net_raw; sys.exit(0 if carries_net_raw(NMAP_RAW) else 'nmap-raw lacks cap_net_raw+eip')" \
    && apt-get purge -y libcap2-bin \
    && rm -rf /var/lib/apt/lists/*
USER easm
