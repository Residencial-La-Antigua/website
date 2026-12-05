#: The residencial's street names. Shared between accounts.models.User.street
#: (a resident's own address) and mercadito.models.Anuncio.calle (an
#: anuncio's optional address), so there's one list to update if a street is
#: ever renamed or added.
STREET_CHOICES = (
    ("", "Selecciona tu calle"),
    ("Amatista", "Amatista"),
    ("Esmeralda", "Esmeralda"),
    ("Jade", "Jade"),
    ("Rubí", "Rubí"),
    ("Topacio", "Topacio"),
    ("Zafiro", "Zafiro"),
)
