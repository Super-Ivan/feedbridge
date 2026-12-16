FROM python:3.12-slim
WORKDIR /app
COPY wheels/ /wheels/
RUN pip install --no-index --no-cache-dir --find-links=/wheels cryptography==51.0.1 PyYAML==6.0.4
COPY service.py snapshot.py sender.py index.html ui.js ./
ENV FB_ROOT=/notes FB_PASSWORD_FILE=/run/password FB_STATE=/state FB_CONTAINER=yes
USER 1000:1001
CMD ["python","-B","-E","-s","service.py"]
