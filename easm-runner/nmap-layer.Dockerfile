# The Nmap layer for CoPilot's EASM runner, built by the MSSP on their own scan host.
#
# CoPilot's published image never contains Nmap (README.md, "Nmap"). This file is an
# example the MSSP runs themselves: it fetches Nmap from nmap.org (or Debian) and adds
# it to the runner's image, under Nmap's own licence, which the MSSP accepts by
# building it (https://nmap.org/book/man-legal.html). Build from this directory:
#
#   # Nmap 7.993 from nmap.org's source, its SHA-256 checked (recommended)
#   docker build -f nmap-layer.Dockerfile -t copilot-easm-nmap:7.993 .
#
#   # Debian 13's Nmap package (7.95), the fallback
#   docker build -f nmap-layer.Dockerfile --target debian -t copilot-easm-nmap:7.95 .
#
# Either way the runner gets a plain `nmap` for version detection and scripts, which run
# without privileges, and a copy at /usr/local/libexec/copilot-easm/nmap-raw carrying
# only the cap_net_raw file capability, for the SYN and UDP scans. Only the runner's
# group may run that copy. Never give Nmap cap_net_admin (it then won't start in a
# container without it) or the setuid bit.
ARG RUNNER_IMAGE=ghcr.io/socfortress/copilot-easm:latest

# --- Building Nmap from source ---------------------------------------------------
# The runner's own image is the build base, so Nmap links against exactly the
# libraries it will run with.
FROM ${RUNNER_IMAGE} AS build
USER root
ARG NMAP_VERSION=7.993
# nmap.org's SHA-256 for nmap-7.993.tar.bz2, from
# https://nmap.org/dist/sigs/nmap-7.993.tar.bz2.digest.txt. A new version needs its own.
ARG NMAP_SHA256=270e55f04915bfcecb5db8feb959d4c5ba86a48c094520a4f1c07571e1c79c59
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential bzip2 ca-certificates curl libpcap-dev libpcre2-dev libssh2-1-dev libssl-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN curl -fsSLo nmap.tar.bz2 "https://nmap.org/dist/nmap-${NMAP_VERSION}.tar.bz2" \
    && echo "${NMAP_SHA256}  nmap.tar.bz2" | sha256sum -c - \
    && tar -xjf nmap.tar.bz2 \
    && cd "nmap-${NMAP_VERSION}" \
    && ./configure --prefix=/usr/local --without-zenmap --without-ndiff --without-ncat --without-nping \
    && make -j"$(nproc)" \
    && make install

# --- The fallback: Debian 13's package -------------------------------------------
FROM ${RUNNER_IMAGE} AS debian
USER root
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libcap2-bin nmap \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o root -g root -m 0755 /usr/local/libexec/copilot-easm \
    && install -o root -g easm -m 0750 /usr/bin/nmap /usr/local/libexec/copilot-easm/nmap-raw \
    && setcap cap_net_raw+eip /usr/local/libexec/copilot-easm/nmap-raw \
    && getcap /usr/local/libexec/copilot-easm/nmap-raw \
    && /usr/bin/nmap --version
USER easm

# --- Nmap from source (the default target) ---------------------------------------
FROM ${RUNNER_IMAGE} AS source
USER root
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        libcap2-bin libpcap0.8t64 libpcre2-8-0 libssh2-1t64 libssl3t64 zlib1g \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/local/bin/nmap /usr/local/bin/nmap
COPY --from=build /usr/local/share/nmap /usr/local/share/nmap
RUN if ldd /usr/local/bin/nmap | grep -q "not found"; then ldd /usr/local/bin/nmap; exit 1; fi \
    && install -d -o root -g root -m 0755 /usr/local/libexec/copilot-easm \
    && install -o root -g easm -m 0750 /usr/local/bin/nmap /usr/local/libexec/copilot-easm/nmap-raw \
    && setcap cap_net_raw+eip /usr/local/libexec/copilot-easm/nmap-raw \
    && getcap /usr/local/libexec/copilot-easm/nmap-raw \
    && /usr/local/bin/nmap --version
USER easm
