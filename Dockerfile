FROM python:3.12-slim
ENV QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends libegl1 libgl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libxkbcommon0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md SECURITY.md LICENSE MANIFEST.in stellarbot.py ./
COPY Dockerfile ./Dockerfile
COPY test/check_python_support.py test/check_python_support.py
RUN python test/check_python_support.py
COPY stellarbot_app/ stellarbot_app/
COPY src/modules/frames/ src/modules/frames/
COPY src/modules/engine/ src/modules/engine/
RUN python -m pip install --no-cache-dir .
RUN useradd --create-home appuser
USER appuser
CMD ["stellarbot", "--smoke-test"]

