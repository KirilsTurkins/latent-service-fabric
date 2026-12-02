FROM docker@sha256:eb952fbf036947347bff9f303878c86ec3df00af0341f4cca59b1d1924d6668d AS docker
FROM python:3.13.17-slim-bookworm@sha256:e32be0e55814a08977501ca863271d9bd02443710db8f2afaf8372e2c4508530
COPY --from=docker /usr/local/bin/docker /usr/bin/docker
ENTRYPOINT ["/usr/local/bin/python3", "-I", "/source/tools/container_runtime/qualification_operator.py"]
