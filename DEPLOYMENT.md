# Ambiente de Producción

## Configurar variables de entorno

[config/settings.py](config/settings.py) lee `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `DATABASE_URL` y `ANALYTICS_SALT` de variables de entorno. Ninguna es necesaria para desarrollo local. `SECRET_KEY` y `ANALYTICS_SALT` tienen valores predefinidos e inseguros de desarrollo, `DEBUG` es igual a `True`, `ALLOWED_HOSTS` a vacío (Django permite `localhost`/`127.0.0.1` automáticamente cuando `DEBUG=True`) y `DATABASE_URL` a una instancia de SQLite local.

```bash
SECRET_KEY="<clave larga y aleatoria>"
DEBUG="False"
ALLOWED_HOSTS="ejemplo.com,www.ejemplo.com"
DATABASE_URL="postgres://usuario:contraseña@host:5432/nombre_db"
ANALYTICS_SALT="<clave larga y aleatoria, distinta de SECRET_KEY>"
```

Opcionalmente, `CONTACT_EMAIL` define el correo de contacto público que aparece en el pie de página (`mailto:`). Es propio de cada comunidad, así que no tiene valor por defecto: si no se define, el pie de página simplemente omite esa línea.

```bash
CONTACT_EMAIL="info@ejemplo.org"
```

## Alpha de Mercadito de Vecinos

Mientras Mercadito de Vecinos está en alpha, solo es accesible mediante una
URL codificada (`/mercadito-<token>/`) y requiere inicio de sesión como el
resto del sitio. Dos variables de entorno controlan esto desde
[config/settings.py](config/settings.py):

- `MERCADITO_ALPHA_URL_TOKEN`: el token que forma la URL codificada.
  Obligatoria en producción: [scripts/start-prod.sh](scripts/start-prod.sh). Hay que
  generarla con algo como
  `python -c "import secrets; print(secrets.token_urlsafe(12))"`, nunca
  elegirla a mano.
- `MERCADITO_ALPHA_ENABLED`: interruptor independiente del token — en
  `False` la ruta responde 404 sin importar si el token es correcto o si el
  usuario tiene sesión iniciada. Por defecto sigue el valor de `DEBUG`
  (activa en desarrollo local, apagada en producción salvo que se active
  explícitamente). Al no ser secreta, conviene definirla como variable de
  repositorio de GitHub Actions (`vars`) en vez de secreto, para poder
  activarla/desactivarla sin tocar secretos.

```bash
MERCADITO_ALPHA_ENABLED="True"
MERCADITO_ALPHA_URL_TOKEN="<token largo y aleatorio>"
```

## Fotos de anuncios del Mercadito en Object Storage

Las fotos de los anuncios (`FotoAnuncio`, ver [mercadito/models.py](mercadito/models.py)) se guardan en un bucket externo compatible con S3 en vez del disco del servidor, para no depender del espacio ni de los respaldos del contenedor en el que corre la app. La selección del backend vive en [config/storages.py](config/storages.py) y es puramente función de estas variables de entorno:

- `ANUNCIOS_BUCKET_NAME`: nombre del bucket. Si no está definida, las fotos se guardan en disco local (`MEDIA_ROOT`) como antes — esto es lo que pasa en desarrollo y en los tests, nunca en producción una vez que el bucket exista.
- `ANUNCIOS_BUCKET_ENDPOINT_URL`, `ANUNCIOS_BUCKET_REGION`: endpoint y región del proveedor.
- `ANUNCIOS_BUCKET_ACCESS_KEY_ID`, `ANUNCIOS_BUCKET_SECRET_ACCESS_KEY`: llaves HMAC de acceso al bucket.

Los nombres de estas variables son intencionalmente neutrales respecto al proveedor: cambiar de Google Cloud Storage a otro proveedor compatible con S3 (Railway, AWS, etc.) es solo cuestión de nuevos valores, no de cambios de código. El bucket es privado — las fotos solo se sirven a través de la vista protegida de Mercadito (`FotoAnuncioImageView`), nunca por una URL pública.

```bash
ANUNCIOS_BUCKET_NAME="<nombre del bucket>"
ANUNCIOS_BUCKET_ENDPOINT_URL="https://storage.googleapis.com"
ANUNCIOS_BUCKET_REGION="us-central1"
ANUNCIOS_BUCKET_ACCESS_KEY_ID="<llave de acceso HMAC>"
ANUNCIOS_BUCKET_SECRET_ACCESS_KEY="<llave secreta HMAC>"
```

## Correo

Cuando alguien se registra, [accounts/notifications.py](accounts/notifications.py) envía un correo a una única dirección configurable (`SIGNUP_NOTIFICATION_EMAIL`) avisando que hay una cuenta nueva pendiente de aprobación. Conviene que sea un buzón compartido o un alias que reenvíe a quienes aprueban cuentas (la lista de quién lo recibe se administra en el proveedor de correo, no en la app), y no el buzón de una sola persona. El remitente es `DEFAULT_FROM_EMAIL`.

**Mantén actualizados los suscriptores de esa dirección.** La app solo conoce una dirección y no sabe quién la recibe de verdad: quién está suscrito (reglas de reenvío, miembros del alias o del grupo) se administra por completo en el proveedor de correo, sin relación con `is_staff` ni con ningún dato de la app. Por eso, mandar el aviso a las personas equivocadas **no se verá como un error** en la app: para ella el envío fue exitoso. Los dos fallos posibles pasan en silencio:

- Si una persona que ya no aprueba cuentas (porque dejó la comunidad o perdió `is_staff`) sigue suscrita, seguirá recibiendo el nombre y el usuario de cada vecino que se registre.
- Si una persona que sí debe aprobar cuentas no está suscrita, o el reenvío dejó de funcionar, las cuentas nuevas quedan pendientes sin que nadie lo sepa, y el vecino que se registró no puede iniciar sesión.

Para evitarlo:

- Revisa los suscriptores cada vez que alguien empiece o deje de aprobar cuentas (junto con el cambio de `is_staff`), y designa a una persona responsable de mantener esa lista.
- Después de cambiar la dirección, el alias o las reglas de reenvío, haz una prueba de extremo a extremo: registra una cuenta de prueba y confirma que el aviso llega a la bandeja final (revisa también el spam). Para verificar solo el tramo hasta Resend, se puede usar temporalmente `delivered@resend.dev` como `SIGNUP_NOTIFICATION_EMAIL`, sabiendo que no llega a nadie y que no comprueba el reenvío.

Para esta funcionalidad, se definen las variables de entorno: `EMAIL_BACKEND`, `RESEND_API_KEY` (la llave de API de Resend), `EMAIL_TIMEOUT` (segundos de espera a la API de Resend, por defecto `5`), `DEFAULT_FROM_EMAIL` y `SIGNUP_NOTIFICATION_EMAIL`, todas ellas son opcionales. Sin ellas, el correo se imprime en la consola en vez de enviarse de verdad. `SIGNUP_NOTIFICATION_EMAIL` no tiene valor por defecto porque identifica a cada comunidad: si no se define, no se envía ningún aviso y se registra una advertencia en el log (el registro de la cuenta no se ve afectado). `DEFAULT_FROM_EMAIL` debe pertenecer a un dominio verificado en Resend.

Por defecto `EMAIL_BACKEND` es el backend de consola, así que en producción hay que definir `EMAIL_BACKEND=anymail.backends.resend.EmailBackend` y `RESEND_API_KEY` en el dashboard de Railway para que el correo se envíe de verdad. Si falta la llave o Resend no responde, el envío simplemente falla y queda registrado en el log vía `logger.exception` sin afectar el registro de la nueva cuenta ni el funcionamiento del contenedor.

El correo se envía por la API HTTPS de Resend (con [django-anymail](https://anymail.dev/en/stable/esps/resend/)) y no por SMTP, porque Railway bloquea el SMTP saliente (puertos 25, 465 y 587) en todos los planes por debajo de Pro; HTTPS (puerto 443) no está bloqueado, y la API funciona también en el plan gratuito de Resend.

## Zona horaria del calendario

`config/settings.py` usa `TIME_ZONE = "UTC"` para toda la aplicación, pero la comunidad de residentes vive físicamente en una sola zona horaria real. `RESIDENT_TZ` en [calendario/timezones.py](calendario/timezones.py) es esa zona horaria: se usa para convertir la hora que un residente escribe en el formulario del calendario a UTC antes de guardarla, y de vuelta a la hora local al mostrarla en el calendario.

De momento, es intencional mantener este valor específico al módulo `calendario` en vez de una configuración global. Si este proyecto se adapta para una comunidad en otra zona horaria, hay que actualizar `RESIDENT_TZ` y `RESIDENT_LOCAL_UTC_OFFSET_MS` (`static/js/calendario.js`) respectivamente.

## Base de datos

El ambiente de desarrollo (`dev`) usa SQLite por defecto, sin servicios adicionales, sin configuración. El ambiente de producción usa Postgres, configurado vía `DATABASE_URL` (parseado con [dj-database-url](https://pypi.org/project/dj-database-url/); el driver es [psycopg](https://www.psycopg.org/psycopg3/)). Esta decisión es intencional: dado el tamaño actual del proyecto (CRUD simple sobre el ORM de Django, sin funcionalidades específicas de Postgres), el riesgo de divergencia entre dev y producción es bajo, así que mantener SQLite en `dev` evita añadir un servicio extra al flujo de desarrollo local. Si el proyecto crece en complejidad, vale la pena revisar esta decisión.

En producción se espera una base de datos administrada externa, apuntada vía `DATABASE_URL`. No hay un contenedor de Postgres en el `Dockerfile` ni en ningún otro lado del repo.

## Archivos estáticos

Con `DEBUG=False`, Django deja de servir archivos estáticos automáticamente. En producción esto lo maneja [WhiteNoise](https://whitenoise.readthedocs.io/): sirve los archivos directamente desde Gunicorn (sin necesidad de nginx u otro servidor aparte), con compresión gzip y nombres de archivo con hash (e.g. `main.00e0ebb078fb.css`) para poder guardarlos en cache de forma segura por mucho tiempo (`Cache-Control: max-age=315360000, immutable`).

[scripts/start-prod.sh](scripts/start-prod.sh) corre `collectstatic` automáticamente al iniciar el contenedor, antes de `migrate` y de levantar Gunicorn. En `dev` no hace falta `collectstatic` en absoluto pues con `DEBUG=True`, Django sirve los archivos directo desde `STATICFILES_DIRS`, sin hash en el nombre.

## Ejecutar con Docker

`docker-compose.yml` es para desarrollo local. No existe un `docker-compose` de producción. Railway construye la imagen directamente desde el [Dockerfile](Dockerfile) y corre su `CMD` por defecto, que es [scripts/start-prod.sh](scripts/start-prod.sh). Para probar esa misma imagen de producción localmente, sin Railway:

```bash
docker build -t website:latest .
docker run --rm -p 8000:8000 \
  -e SECRET_KEY="<clave larga y aleatoria>" \
  -e ALLOWED_HOSTS="localhost,127.0.0.1" \
  -e DATABASE_URL="postgres://usuario:contraseña@host:5432/nombre_db" \
  -e ANALYTICS_SALT="<clave larga y aleatoria, distinta de SECRET_KEY>" \
  -e MERCADITO_ALPHA_URL_TOKEN="<token largo y aleatorio>" \
  website:latest
```

[scripts/start-prod.sh](scripts/start-prod.sh) falla al arrancar, con un mensaje que nombra la variable, si falta o está vacía alguna de `SECRET_KEY`, `ALLOWED_HOSTS`, `DATABASE_URL`, `ANALYTICS_SALT` o `MERCADITO_ALPHA_URL_TOKEN`. Esto evita que producción corra en silencio con los valores inseguros de desarrollo de [config/settings.py](config/settings.py). El script además fuerza `DEBUG=False`, así que no hace falta definirla en el dashboard de Railway.

La app escucha en el puerto definido por la variable de entorno `PORT` (por defecto `8000`). Esto es para compatibilidad con plataformas como Railway que asignan su propio puerto dinámicamente.

### Concurrencia (workers de Gunicorn)

[scripts/start-prod.sh](scripts/start-prod.sh) arranca Gunicorn con `--workers 3` y la clase de worker por defecto (`sync`). Cada worker es un proceso de sistema operativo independiente que atiende **una petición a la vez**. Con 3 workers, la app procesa como máximo 3 peticiones simultáneas; cualquier petición adicional espera en cola a nivel del socket hasta que un worker quede libre. Cada worker maneja su propia petición de forma totalmente independiente.

Gunicorn no impone un máximo de workers; su documentación sugiere `(2 × cores) + 1` como punto de partida. Si la concurrencia real llegara a ser un cuello de botella, las dos palancas estándar serían aumentar `--workers` (limitado por CPU/RAM disponibles, ya que cada worker carga su propia copia completa de la app) o cambiar a una clase de worker con hilos o async (`gthread`, `gevent`), que permite que un mismo worker atienda varias peticiones en vuelo a la vez.

## Desplegar en Railway

Railway es la plataforma de producción actual. Tiene integración nativa con GitHub: cada push a `main` dispara un build y deploy automáticos, sin intervención de GitHub Actions. [.github/workflows/ci.yml](.github/workflows/ci.yml) solo corre el job `test` (lint + test suite) en cada push. El deploy real lo maneja Railway por su cuenta.

**Variables de entorno** (configuradas en el dashboard de Railway):

- `SECRET_KEY`, `DATABASE_URL`, `ANALYTICS_SALT`, `ALLOWED_HOSTS`, `MERCADITO_ALPHA_URL_TOKEN`. Todas son obligatorias; el arranque falla si falta alguna (`DEBUG=False` lo fija el propio script). Sin `ALLOWED_HOSTS` todas las peticiones se rechazan con `DisallowedHost`.
- `CONTACT_EMAIL` (opcional): el correo de contacto del pie de página. Sin ella, el pie de página no muestra ninguno.
- Opcionalmente, las variables del envío de notificaciones por correo (ver [Correo](#correo)): `EMAIL_BACKEND`, `RESEND_API_KEY`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL` y `SIGNUP_NOTIFICATION_EMAIL`.
- `DJANGO_SUPERUSER_EMAIL`, `DJANGO_SUPERUSER_USERNAME`: no son variables propias de este proyecto, sino las que [`manage.py createsuperuser --noinput`](https://docs.djangoproject.com/en/stable/ref/django-admin/#createsuperuser) de Django lee para crear el primer administrador sin que nada en el arranque automático (`scripts/start-prod.sh`) las use. Sirven para el bootstrap inicial corriendo el comando manualmente (p. ej. `railway run -- uv run manage.py createsuperuser --noinput`, junto con `DJANGO_SUPERUSER_PASSWORD` -definido solo durante la corrida inicial). Dejarlas en el dashboard no tiene efecto en deploys posteriores.

Railway termina HTTPS en su propio proxy de borde y reenvía `X-Forwarded-Proto` a la app. `config/settings.py` configura `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` para reconocer el esquema público a partir de ese encabezado. Esto es seguro porque Railway no permite que el contenedor reciba tráfico externo directo, sino que lo único que le llega a Gunicorn pasa por ese proxy, que es quien pone el encabezado.
