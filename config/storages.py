def anuncios_storage_backend(env):
    """Builds the STORAGES["anuncios"] backend config used by
    FotoAnuncio.imagen (mercadito/models.py, MV3-h): an S3-compatible
    bucket when ANUNCIOS_BUCKET_NAME is set in env, local disk otherwise
    (dev, tests). The env var names are provider-agnostic on purpose:
    moving from one S3-compatible provider to another later is just new
    values, no code changes."""
    bucket_name = env.get("ANUNCIOS_BUCKET_NAME", "")
    if not bucket_name:
        return {"BACKEND": "django.core.files.storage.FileSystemStorage"}

    return {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": bucket_name,
            "endpoint_url": env.get("ANUNCIOS_BUCKET_ENDPOINT_URL", ""),
            "region_name": env.get("ANUNCIOS_BUCKET_REGION", ""),
            "access_key": env.get("ANUNCIOS_BUCKET_ACCESS_KEY_ID", ""),
            "secret_key": env.get("ANUNCIOS_BUCKET_SECRET_ACCESS_KEY", ""),
            # The bucket is private; photos are only ever read server-side
            # by FotoAnuncioImageView, never via a public or signed URL.
            "default_acl": None,
            "querystring_auth": False,
            "file_overwrite": False,
        },
    }
