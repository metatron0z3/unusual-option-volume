FROM python:3.12-slim-bookworm

ENV MPLCONFIGDIR=/tmp/matplotlib \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY *.py *.mjs ./
COPY prompts/ prompts/

RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir --editable .

RUN useradd --create-home --uid 1000 --shell /bin/sh uov \
    && mkdir -p /app/input /app/output /app/results /app/z2LLM /home/uov/.cache/huggingface \
    && chown -R uov:uov /app /home/uov

USER uov

CMD ["uov", "--help"]
