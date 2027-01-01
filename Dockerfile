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
    && chown -R bot:bot /app

# Production entry point, Bale adapter and all response/retrieval modules.
# NOTE: keep this list in sync with the top-level imports of EntekhabVahedBot.py
# (voice, distilled, resilience, knowledge/) — a missing file crashes the bot.
COPY EntekhabVahedBot.py api_llm.py deep.py distilled.py fallback.py llm.py prompts.py reactions.py resilience.py retrieval.py voice.py ./
COPY knowledge ./knowledge
COPY src ./src
COPY courses.xlsx professors.txt knowledge_base.txt curriculum.pdf distilled_professors.json knowledge_index.json ./

USER bot
CMD ["python", "EntekhabVahedBot.py"]
