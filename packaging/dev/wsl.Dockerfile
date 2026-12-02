# Build-time Docker only. End users import the authenticated rootfs with WSL2.
FROM python@sha256:e32be0e55814a08977501ca863271d9bd02443710db8f2afaf8372e2c4508530 AS python
FROM ubuntu@sha256:008173c23f95b170204355c12626cb5a965d779a7e1283b09e9cffbb1bf33ca3
ARG DEBIAN_FRONTEND=noninteractive
ARG UBUNTU_SNAPSHOT=20261129T120000Z
# The pinned Python image supplies TLS roots until the pinned Ubuntu CA package
# is installed. Repository signatures remain checked by Ubuntu's archive keyring.
COPY --from=python /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
# Hosted runners may block port 80. Keep the pinned snapshot and Ubuntu
# signature checks, but fetch both signed archives over HTTPS.
RUN grep -q 'http://archive.ubuntu.com/ubuntu' /etc/apt/sources.list.d/ubuntu.sources \
    && grep -q 'http://security.ubuntu.com/ubuntu' /etc/apt/sources.list.d/ubuntu.sources \
    && sed -i \
    -e 's|http://archive.ubuntu.com/ubuntu|https://archive.ubuntu.com/ubuntu|g' \
    -e 's|http://security.ubuntu.com/ubuntu|https://security.ubuntu.com/ubuntu|g' \
    /etc/apt/sources.list.d/ubuntu.sources
# Hashes for the complete package closure come from Ubuntu's signed indexes.
COPY ubuntu-packages.lock install-ubuntu-packages.sh /tmp/
RUN sh /tmp/install-ubuntu-packages.sh "$UBUNTU_SNAPSHOT" /tmp/ubuntu-packages.lock \
    && rm -f /tmp/install-ubuntu-packages.sh /tmp/ubuntu-packages.lock \
    && rm -rf /var/lib/apt/lists/*
COPY --from=python /usr/local/ /usr/local/
RUN rm -rf /usr/local/lib/python3.13/site-packages /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13
COPY helper.pyz /opt/latent-dev/helper.pyz
COPY wsl.conf /etc/wsl.conf
COPY rootfs_inventory.py /opt/latent-dev/rootfs_inventory.py
COPY LSF-LICENSE /opt/latent-dev/LSF-LICENSE
COPY LSF-NOTICE /opt/latent-dev/LSF-NOTICE
COPY source.json /opt/latent-dev/source.json
RUN ldconfig && chmod 0755 /opt/latent-dev && chmod 0644 /opt/latent-dev/* /etc/wsl.conf \
    && /usr/local/bin/python3.13 -I /opt/latent-dev/rootfs_inventory.py \
    && /usr/bin/python3 -I -c 'import ctypes, fcntl, hashlib, json, ssl, subprocess, tarfile, zipfile' \
    && /usr/local/bin/python3.13 -I -c 'import bz2, ctypes, dbm.gnu, fcntl, hashlib, lzma, readline, sqlite3, ssl, zipfile; import sys; assert sys.version_info[:3] == (3, 13, 17)'
# No listener, system service, compiler, kernel or caller credentials in this image.
CMD ["/usr/sbin/nologin"]
