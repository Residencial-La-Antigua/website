# Cómo contribuir con este proyecto

## Ejecutar con Docker

```bash
docker compose up --build
```

El sitio quedará disponible en http://localhost:8000.

## Variables de entorno en desarrollo

Las variables de producción están en [DEPLOYMENT.md](DEPLOYMENT.md). Ninguna es obligatoria para desarrollar, pero algunas partes del sitio no se ven hasta definirlas:

- `CONTACT_EMAIL`: correo de contacto del pie de página. Sin ella, el pie de página omite esa línea.
- `SIGNUP_NOTIFICATION_EMAIL`: destinatario del aviso de cuenta nueva. Sin ella no se envía (ni se imprime) ningún correo al registrarse una cuenta; solo se registra una advertencia.
- `MERCADITO_ALPHA_URL_TOKEN`: ver [Desarrollo Local para Mercadito de Vecinos](#desarrollo-local-para-mercadito-de-vecinos).

## Migraciones

- `docker compose up` ejecuta `migrate` automáticamente al iniciar el contenedor, así que las migraciones existentes se aplican solas.
- Si corres el proyecto directo en el host (`uv run manage.py runserver`, sin Docker), `migrate` no es automático: hay que correrlo a mano después de traer cambios que incluyan migraciones nuevas.
- `makemigrations` nunca es automático. Cada vez que se modifique un modelo hay que generar el archivo de migración a mano y commitearlo:

```bash
uv run manage.py makemigrations
uv run manage.py migrate
```

## Autenticación

Las cuentas de vecinos se registran en `/accounts/signup/` pero quedan inactivas (`is_active=False`) hasta que un administrador las aprueba desde `/admin/` (acción "Aprobar cuentas seleccionadas" sobre el modelo Usuario). Al registrarse, se envía un correo a la dirección `SIGNUP_NOTIFICATION_EMAIL` avisando que hay una cuenta pendiente de aceptar. En desarrollo local el backend de correo imprime el mensaje en la consola en vez de enviarlo, **pero sólo si `SIGNUP_NOTIFICATION_EMAIL` está definida**: no tiene valor por defecto, así que sin ella no se envía nada y solo se registra una advertencia en el log.

Para crear un administrador local:

```bash
uv run manage.py createsuperuser
```

... o dentro de Docker:

```
docker compose exec web uv run manage.py createsuperuser
```

## Formato de código

- **Python:** [Ruff](https://docs.astral.sh/ruff/) (instalado como dependencia de desarrollo). Corre:

  ```bash
  uv run ruff format .
  uv run ruff check .
  ```

  El CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) corre `ruff check .`, `ruff format --check .` y `manage.py test` en cada push a `main` y en cada pull request.

- **HTML/CSS/JS:** [Prettier](https://prettier.io/). El repo trae `.prettierrc` con la configuración compartida; basta con tener la extensión de Prettier del editor activada (o correr `npx prettier --write .` si prefieres la CLI). Por ahora esto no está forzado automáticamente (sin pre-commit hook ni CI) — depende de que cada quien lo corra o tenga formato-al-guardar activado.
  - **Los templates de Django (`templates/**/_.html`, `accounts/templates/\*\*/_.html`) están excluidos vía `.prettierignore`.** El parser HTML de Prettier no entiende las etiquetas `{% %}` de Django y puede partirlas en dos líneas cuando son largas y eso rompe el parser de templates de Django. Si en algún momento se quiere formatear estos archivos, hace falta un plugin de Prettier que entienda templates de Django/Jinja, no el parser HTML plano.

## Correr pruebas

Dentro de Docker ...

```bash
docker compose exec web uv run manage.py test
```

```bash
uv run manage.py test  # corre todas las pruebas
uv run manage.py test accounts  # corre las pruebas de una app
uv run manage.py test calendario
uv run manage.py test calendario.tests.EventListViewTests.test_no_params_uses_current_month  # corre una prueba específica
```

## Analítica

Todo el sitio ha instrumentado utilizando [Umami](https://umami.is/) — `templates/base.html` incluye `templates/_umami.html`, o sea que aplica a cualquier página que extienda `base.html`. Umami no usa cookies ni recolecta datos de usuarios visitantes. En el caso de usuarios registrados, Umami lleva control de las sesiones mediante un ID derivado con hash, de manera que ningún usuario pueda ser identificado personalmente. Esto con el propósito de entender las interacciones con la funcionalidad del portal.

Para no contaminar las estadísticas durante el desarrollo o pruebas locales, hay dos opciones:

- Comentar temporalmente el `{% include "_umami.html" %}` en `templates/base.html`.
- Excluir el propio navegador manualmente según la documentación de Umami: https://docs.umami.is/docs/exclude-my-own-visits

## Tecnología (Tech Stack)

- **Backend:** Django

## Desarrollo Local para Mercadito de Vecinos

Esta funcionalidad se encuentra en alpha así que todavía no tiene un enlace en la navegación. La única manera de accesar esta funcionalidad es directamente por medio de su URL:

- La URL es `/mercadito-<MERCADITO_ALPHA_URL_TOKEN>/`. En desarrollo, el valor de `MERCADITO_ALPHA_URL_TOKEN` es `dev-alpha` por defecto. De esta forma se puede ingresar al Mercadito por medio de `/mercadito-dev-alpha/`.
- Las fotos de los anuncios (`FotoAnuncio`) se guardan en disco local automáticamente en desarrollo — no hace falta configurar un bucket externo (`ANUNCIOS_BUCKET_NAME`) salvo que se quiera probar esa integración específicamente.

## TODO

### Para ambiente de producción

- [ ] Configurar `LOGGING` para producción — hoy no hay nada configurado más allá del comportamiento por defecto de Django (stdout/stderr, capturado por `docker compose logs`, sin niveles ni estructura).
- [ ] Configurar `ADMINS` y `MANAGERS` — sin esto nadie recibe aviso por correo ante un error 500. `EMAIL_BACKEND` y el resto de la configuración de correo ya están listos: hoy se usan para avisar a la dirección `SIGNUP_NOTIFICATION_EMAIL` de cuentas nuevas pendientes de aprobación (`accounts/notifications.py`).
- [ ] Agregar plantillas de error personalizadas (`404.html`, `500.html`, `403.html`, `400.html` en la raíz de `templates/`) — hoy Django sirve sus páginas de error genéricas, sin el diseño del sitio.
- [ ] Configurar `CACHES` — no está definido, así que cada proceso de Gunicorn usa su propio cache en memoria local (inconsistente entre workers). Baja prioridad mientras no se use el framework de cache de Django en ninguna vista.
