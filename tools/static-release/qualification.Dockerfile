# Disposable frontend qualification only. Keep the same pinned interpreters as
# the runtime and edge tests without installing from a moving package index.
FROM ghcr.io/project-zot/zot-minimal-linux-amd64@sha256:f1ffb7a5bbddc0feea83646e29c587ecf39b3193733b447749d4c9ead111a395 AS registry
FROM python:3.13.17-slim-bookworm@sha256:e32be0e55814a08977501ca863271d9bd02443710db8f2afaf8372e2c4508530 AS python
FROM node:24.22.3-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530 AS node
FROM ubuntu:24.04@sha256:008173c23f95b170204355c12626cb5a965d779a7e1283b09e9cffbb1bf33ca3
COPY --from=registry /usr/local/bin/zot-linux-amd64-minimal /usr/local/bin/zot
COPY --from=python /usr/local/ /usr/local/
COPY --from=python /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
# The offline registry and HTTPS edge both generate short-lived test certificates.
COPY --from=python /usr/bin/openssl /usr/bin/openssl
COPY --from=python /etc/ssl/openssl.cnf /usr/lib/ssl/openssl.cnf
COPY --from=node /usr/local/bin/node /usr/local/bin/node
RUN ln -s /usr/local/bin/python3 /usr/bin/python3 \
    && /usr/bin/openssl version \
    && /usr/bin/python3 -I -c "import gzip, hashlib, json, ssl, subprocess, urllib.request" \
    && node -e "require('node:assert/strict').equal(process.version, 'v24.22.3')" \
    && useradd --create-home --uid 10001 frontend
USER 10001:10001
WORKDIR /home/frontend
ENTRYPOINT ["node"]
