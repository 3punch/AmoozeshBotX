FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src:/app

WORKDIR /app

COPY requirements.txt ./
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt \
    && groupadd --system bot \
    && useradd --system --gid bot --create-home bot \
    && mkdir -p /app/.state \
    && chown -R bot:bot /app

# Production entry point, Bale adapter and all response/retrieval modules.
COPY EntekhabVahedBot.py api_llm.py deep.py fallback.py llm.py prompts.py reactions.py retrieval.py ./
COPY src ./src
COPY courses.xlsx professors.txt knowledge_base.txt curriculum.pdf ./

USER bot
CMD ["python", "EntekhabVahedBot.py"]
