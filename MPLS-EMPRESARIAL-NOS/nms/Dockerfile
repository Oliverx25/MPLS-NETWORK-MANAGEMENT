# pysnmp y twilio traen ruedas para glibc. En Alpine suelen pedir compilador.
FROM python:3.12-slim

WORKDIR /opt/nms
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

EXPOSE 8050
CMD ["python", "-u", "app.py"]
