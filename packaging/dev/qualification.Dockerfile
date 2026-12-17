# Qualification OS prerequisites only: no LSF source, runtime compiler or SDK.
FROM python@sha256:e32be0e55814a08977501ca863271d9bd02443710db8f2afaf8372e2c4508530 AS python
FROM ubuntu@sha256:008173c23f95b170204355c12626cb5a965d779a7e1283b09e9cffbb1bf33ca3 AS prerequisites
ARG DEBIAN_FRONTEND=noninteractive
ARG UBUNTU_SNAPSHOT=20261215T000000Z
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
# Docker gives each direct/SSH host, including the devcontainer peer, a
# separate local volume populated with the two private account homes.
# The writable image layer cannot back an ext4 transaction store.
VOLUME ["/home"]
ENTRYPOINT ["/usr/local/bin/python3.13", "-I", "-B", "/qualification/dev_packaged_linux_entry.py"]
