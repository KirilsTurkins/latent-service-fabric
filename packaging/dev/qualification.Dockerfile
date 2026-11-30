# Qualification OS prerequisites only: no LSF source, runtime compiler or SDK.
FROM python@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419 AS python
FROM ubuntu@sha256:008173c23f95b170204355c12626cb5a965d779a7e1283b09e9cffbb1bf33ca3 AS prerequisites
ARG DEBIAN_FRONTEND=noninteractive
ARG UBUNTU_SNAPSHOT=20261129T120000Z
COPY --from=python /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
# Hashes for the complete package closure come from Ubuntu's signed indexes.
COPY ubuntu-packages.lock install-ubuntu-packages.sh /tmp/
RUN sh /tmp/install-ubuntu-packages.sh "$UBUNTU_SNAPSHOT" /tmp/ubuntu-packages.lock \
    && rm -f /tmp/install-ubuntu-packages.sh /tmp/ubuntu-packages.lock \
    && rm -rf /var/lib/apt/lists/*
COPY --from=python /usr/local/ /usr/local/
RUN rm -rf /usr/local/lib/python3.13/site-packages /usr/local/bin/pip* \
    && ldconfig \
    && useradd --uid 23001 --create-home --shell /bin/bash lsfqa \
    && useradd --uid 23002 --create-home --shell /bin/bash lsfremote \
    && chmod 0700 /home/lsfqa /home/lsfremote \
    && passwd -d lsfremote \
    && passwd -d lsfqa
FROM prerequisites
# This helper was independently authenticated and extracted before image build.
# It is copied here, and will execute only as the dedicated unprivileged users.
COPY --chown=0:0 helper.pyz /opt/latent-dev/helper.pyz
COPY --chown=0:0 conductor/ /qualification/
RUN chmod 0755 /opt/latent-dev /qualification \
    && chmod 0644 /opt/latent-dev/helper.pyz /qualification/*.py
ENTRYPOINT ["/usr/local/bin/python3.13", "-I", "-B", "/qualification/dev_packaged_linux_entry.py"]
