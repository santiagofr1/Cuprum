# Cuprum on top of the official KiCad 10 image (kicad-cli, pcbnew, ngspice). Targets: runtime (default), test.
FROM ghcr.io/astral-sh/uv:0.9.5 AS uv

FROM kicad/kicad:10.0 AS runtime
USER root
COPY --from=uv /uv /usr/local/bin/uv
# the system python (it has pcbnew); numpy and the rest go into a venv that sees it
RUN uv venv --system-site-packages /opt/venv
COPY requirements.txt /tmp/requirements.txt
RUN uv pip install --python /opt/venv/bin/python -r /tmp/requirements.txt && rm /tmp/requirements.txt
COPY cuprum /opt/cuprum/cuprum
RUN mkdir -p /home/cuprum && chmod 1777 /home/cuprum
ARG CUPRUM_COMMIT=unknown
ARG CUPRUM_VERSION=unknown
# the KiCad image has its own values for these; ghcr.io refuses an image whose source is another repository
LABEL cuprum.commit=$CUPRUM_COMMIT \
      org.opencontainers.image.title=Cuprum \
      org.opencontainers.image.description="Checks of KiCad 10 boards, in a local web page" \
      org.opencontainers.image.source=https://github.com/santiagofr1/Cuprum \
      org.opencontainers.image.url=https://github.com/santiagofr1/Cuprum \
      org.opencontainers.image.documentation=https://github.com/santiagofr1/Cuprum \
      org.opencontainers.image.authors=santiagofr1 \
      org.opencontainers.image.vendor=santiagofr1 \
      org.opencontainers.image.version=$CUPRUM_VERSION
ENV HOME=/home/cuprum \
    CUPRUM_BIND=0.0.0.0 \
    CUPRUM_COMMIT=$CUPRUM_COMMIT \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/opt/cuprum
WORKDIR /opt/cuprum
USER 1000
ENTRYPOINT ["/opt/venv/bin/python", "-m", "cuprum"]

FROM runtime AS test
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY requirements-dev.txt /tmp/requirements-dev.txt
RUN uv pip install --python /opt/venv/bin/python -r /tmp/requirements-dev.txt && rm /tmp/requirements-dev.txt \
    && /opt/venv/bin/playwright install --with-deps chromium && chmod -R a+rX /ms-playwright
COPY tests /opt/cuprum/tests
COPY CHANGELOG.md /opt/cuprum/
RUN chown 1000:1000 /opt/cuprum
USER 1000
ENTRYPOINT ["/opt/venv/bin/python", "-m", "pytest"]
