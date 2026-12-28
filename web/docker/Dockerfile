# Imagen de piedrasonic-web.
#
# Alpine porque pesa poco y trae ffmpeg en sus repositorios: el programa no
# necesita nada más (cero dependencias de Python).

FROM python:3.12-alpine

RUN apk add --no-cache ffmpeg tzdata

WORKDIR /app
COPY recorder.py /app/recorder.py
COPY psr /app/psr

# Los datos y las grabaciones van fuera, en volúmenes: la imagen es desechable.
VOLUME ["/datos", "/grabaciones"]

ENV TZ=Europe/Madrid
EXPOSE 8901

CMD ["python3", "/app/recorder.py", "--datos", "/datos", "--grabaciones", "/grabaciones", "--puerto", "8901"]
