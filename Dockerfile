# ConvertirDoc — one image for the two services (website and conversion service).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 LANG=C.UTF-8 LC_ALL=C.UTF-8

# LibreOffice (office documents), pandoc (HTML, Markdown, EPUB), Tesseract (reading scans)
# and fonts with the same dimensions as the common Windows fonts.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
      pandoc \
      tesseract-ocr tesseract-ocr-fra tesseract-ocr-eng tesseract-ocr-spa tesseract-ocr-deu \
      tesseract-ocr-ita tesseract-ocr-por tesseract-ocr-ara \
      fontconfig fonts-liberation fonts-dejavu-core fonts-crosextra-carlito fonts-crosextra-caladea fonts-noto-core \
 && rm -rf /var/lib/apt/lists/* \
 && fc-cache -f

WORKDIR /srv/app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY wsgi.py gunicorn.conf.py ./

RUN useradd --system --uid 10001 --home-dir /srv/app convert \
 && mkdir -p /srv/data /srv/jobs \
 && chown -R convert:convert /srv/data /srv/jobs
USER convert
ENV DATA_DIR=/srv/data JOBS_DIR=/srv/jobs

EXPOSE 8000
CMD ["gunicorn", "-c", "gunicorn.conf.py", "wsgi:app"]
