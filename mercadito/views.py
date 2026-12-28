from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.formats import date_format
from django.views import View
from django.views.generic import DetailView, FormView, ListView, UpdateView
from PIL import Image

from .dates import add_months
from .forms import AnuncioForm
from .models import Anuncio, FotoAnuncio, ReporteAnuncio
from .validators import FOTO_ANUNCIO_FORMAT_CONTENT_TYPES


class AlphaGatedMixin:
    """Applies the MERCADITO_ALPHA_ENABLED kill switch (see
    config/settings.py) to every mercadito view. Mix this in before
    LoginRequiredMixin so a disabled alpha always 404s, even for a
    logged-in resident, instead of leaking whether the route exists via a
    login redirect. Removed entirely once Mercadito leaves alpha (#89)."""

    def dispatch(self, request, *args, **kwargs):
        if not settings.MERCADITO_ALPHA_ENABLED:
            raise Http404
        response = super().dispatch(request, *args, **kwargs)
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response


#: The listing page's category tabs (MV2-d), in display order. "todos" is a
#: sentinel (not a real Anuncio.Categoria value) meaning no category filter.
CATEGORIA_TABS = (
    ("todos", "Todos"),
    (Anuncio.Categoria.ARTICULO, "Artículos"),
    (Anuncio.Categoria.SERVICIO, "Servicios"),
    (Anuncio.Categoria.EVENTO, "Eventos"),
)


class ListadoAnunciosView(AlphaGatedMixin, LoginRequiredMixin, ListView):
    """Home page of Mercadito de Vecinos (MV2-b/c/d/e): published,
    still-valid anuncios as cards (MV1-a/b/c), filterable by category tab
    via ?categoria= and paginated (settings.ITEMS_POR_PAGINA per page).
    Only reachable via the coded URL in config/urls.py while the alpha
    isn't linked from the nav (#89).

    Artículos and Servicios sort newest-first (by fecha_verificacion, same
    as publication order); Eventos sort by soonest fecha_evento first —
    these two orders aren't comparable on one axis, so "Todos" falls back
    to the newest-first order it shares with Artículo/Servicio."""

    template_name = "mercadito/listado.html"
    context_object_name = "anuncios"

    def get_paginate_by(self, queryset):
        return settings.ITEMS_POR_PAGINA

    def get_categoria_activa(self):
        categoria = self.request.GET.get("categoria")
        valores_validos = {valor for valor, _ in CATEGORIA_TABS}
        return categoria if categoria in valores_validos else "todos"

    def get_queryset(self):
        hoy = timezone.now().date()
        categoria_activa = self.get_categoria_activa()
        queryset = Anuncio.objects.filter(
            estado=Anuncio.Estado.PUBLICADO, fecha_vencimiento__gte=hoy
        )
        if categoria_activa == Anuncio.Categoria.EVENTO:
            return queryset.filter(categoria=categoria_activa).order_by(
                "fecha_evento"
            )
        if categoria_activa != "todos":
            queryset = queryset.filter(categoria=categoria_activa)
        return queryset.order_by("-fecha_verificacion")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        categoria_activa = self.get_categoria_activa()
        context["categoria_activa"] = categoria_activa
        context["tabs"] = [
            {
                "categoria": categoria,
                "label": label,
                "activa": categoria == categoria_activa,
            }
            for categoria, label in CATEGORIA_TABS
        ]
        return context


#: "Mis anuncios" tabs (MV5-a), in display order. Unlike CATEGORIA_TABS
#: these filter on estado, not categoria; "inactivos" groups two estados
#: that both mean "not currently shown in the mercadito, not archived".
MIS_ANUNCIOS_TABS = (
    ("publicados", "Publicados"),
    ("inactivos", "Inactivos"),
    ("archivados", "Archivados"),
)


class MisAnunciosView(AlphaGatedMixin, LoginRequiredMixin, ListView):
    """ "Mis anuncios" (MV5-a): the resident's own anuncios, grouped into
    tabs by estado — Publicados, Inactivos (vencido or oculto_reportes)
    and Archivados. Always filtered to proveedor=request.user; there's no
    anuncio id in this URL, so there's nothing for another resident's
    anuncios to leak through.

    Rows get Editar (MV5-b), Archivar/Reactivar (MV5-c) and the "Sigue
    disponible" verification banner (MV5-d,
    Anuncio.necesita_verificacion) — this view itself started read-only
    (MV5-a) and grew those as each ticket landed."""

    template_name = "mercadito/mis_anuncios.html"
    context_object_name = "anuncios"

    def get_tab_activa(self):
        tab = self.request.GET.get("tab")
        valores_validos = {valor for valor, _ in MIS_ANUNCIOS_TABS}
        return tab if tab in valores_validos else "publicados"

    def get_queryset(self):
        queryset = Anuncio.objects.filter(proveedor=self.request.user)
        tab_activa = self.get_tab_activa()
        if tab_activa == "publicados":
            queryset = queryset.filter(estado=Anuncio.Estado.PUBLICADO)
        elif tab_activa == "inactivos":
            queryset = queryset.filter(
                estado__in=[
                    Anuncio.Estado.VENCIDO,
                    Anuncio.Estado.OCULTO_REPORTES,
                ]
            )
        else:
            queryset = queryset.filter(estado=Anuncio.Estado.ARCHIVADO)
        return queryset.order_by("-fecha_verificacion")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tab_activa = self.get_tab_activa()
        publicados_count = Anuncio.objects.filter(
            proveedor=self.request.user, estado=Anuncio.Estado.PUBLICADO
        ).count()
        context["tab_activa"] = tab_activa
        context["tabs"] = [
            {
                "tab": tab,
                "label": (
                    f"{label} ({publicados_count}/"
                    f"{settings.MAX_ANUNCIOS_PUBLICADOS})"
                    if tab == "publicados"
                    else label
                ),
                "activa": tab == tab_activa,
            }
            for tab, label in MIS_ANUNCIOS_TABS
        ]
        return context


class DetalleAnuncioView(AlphaGatedMixin, LoginRequiredMixin, DetailView):
    """Full anuncio detail (MV4-a): all fields, up to a 3-photo gallery, and
    Evento's fecha/hora/lugar (lugar_evento is optional, see AnuncioForm).

    A non-published anuncio (expired, archived, hidden by reports) 404s for
    anyone except its own proveedor or staff — same "don't leak existence"
    rationale as AlphaGatedMixin, just keyed on the anuncio instead of the
    whole alpha. Contacting the proveedor (MV4-b), the address (MV4-c),
    reporting (MV4-d, for anyone else's anuncio) and the owner-only
    Editar/Archivar actions (MV4-e, reusing EditarAnuncioView/
    ArchivarAnuncioView directly rather than any new logic here) are all
    earlier tickets now; assembling actions by ownership more broadly
    (MV4-f) is the one ticket in this epic still left."""

    model = Anuncio
    template_name = "mercadito/detalle.html"
    context_object_name = "anuncio"

    def get_object(self, queryset=None):
        anuncio = super().get_object(queryset)
        usuario = self.request.user
        es_propio_o_staff = usuario == anuncio.proveedor or usuario.is_staff
        if anuncio.estado != Anuncio.Estado.PUBLICADO and not es_propio_o_staff:
            raise Http404
        return anuncio

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["ya_reportado"] = ReporteAnuncio.objects.filter(
            anuncio=self.object, usuario=self.request.user
        ).exists()
        return context


class FotoAnuncioImageView(AlphaGatedMixin, LoginRequiredMixin, View):
    """Serves an anuncio's photo file.

    Photos are deliberately not exposed under /media/ (see MEDIA_ROOT in
    config/settings.py, and MV3-b's acceptance criteria): this view is the
    only way to fetch one, gated the same way as the rest of the mercadito
    (see MV2-a). Visibility follows the same rule as DetalleAnuncioView:
    a non-published anuncio's photos 404 for anyone but its own proveedor
    or staff, so this endpoint can't be used as a side channel around that
    page's "don't leak existence" gating."""

    def get(self, request, anuncio_id, pk):
        foto = get_object_or_404(
            FotoAnuncio.objects.select_related("anuncio"),
            pk=pk,
            anuncio_id=anuncio_id,
        )
        anuncio = foto.anuncio
        es_propio_o_staff = (
            request.user == anuncio.proveedor or request.user.is_staff
        )
        if anuncio.estado != Anuncio.Estado.PUBLICADO and not es_propio_o_staff:
            raise Http404

        # Content-Type is never guessed from the stored filename: even
        # though resize_foto_anuncio names new fotos from their verified
        # format (not the originally uploaded, attacker-controlled name),
        # trusting the name here would still be one less layer against a
        # mismatched Content-Type being used to serve a browser-sniffable
        # response (e.g. as text/html) for whatever bytes are stored.
        with Image.open(foto.imagen) as img:
            formato = "JPEG" if img.format == "MPO" else img.format
        content_type = FOTO_ANUNCIO_FORMAT_CONTENT_TYPES.get(formato)
        if content_type is None:
            raise Http404
        foto.imagen.seek(0)

        response = FileResponse(
            foto.imagen.open("rb"), content_type=content_type
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


class ReportarAnuncioView(AlphaGatedMixin, LoginRequiredMixin, View):
    """Toggles the requesting resident's report of an anuncio (MV4-d): a
    plain form POST (no fetch/JSON — the confirm-before-reporting step is
    handled client-side in static/js/mercadito.js, which only submits the
    form once) that redirects back to the detail page, or to the listing
    if reporting this one just hid it.

    Idempotent per resident via ReporteAnuncio's unique_reporte_por_anuncio_y_usuario
    constraint: a first POST reports, a second reverts it. Crossing
    settings.REPORTES_PARA_OCULTAR distinct reports flips the anuncio to
    oculto_reportes, same as any other non-publicado estado — it then
    stops appearing in the listing and 404s for anyone but its own
    proveedor or staff (DetalleAnuncioView.get_object).

    Only a currently publicado anuncio can be reported at all: besides
    matching that same "don't leak existence" rule for anything else
    (an archivado/vencido/oculto_reportes one 404s here too, instead of
    being reportable by pk alone), this also protects the estado write
    below — without it, reporting a non-publicado anuncio past the
    threshold would silently stomp its real estado (e.g. archivado)
    with oculto_reportes, breaking the invariant Anuncio.puede_reactivarse
    relies on (see mercadito_mis_anuncios memory)."""

    def post(self, request, pk):
        with transaction.atomic():
            anuncio = get_object_or_404(
                Anuncio.objects.select_for_update(),
                pk=pk,
                estado=Anuncio.Estado.PUBLICADO,
            )
            if anuncio.proveedor == request.user:
                raise Http404

            reporte, created = ReporteAnuncio.objects.get_or_create(
                anuncio=anuncio, usuario=request.user
            )
            if created:
                if anuncio.reportes.count() >= settings.REPORTES_PARA_OCULTAR:
                    anuncio.estado = Anuncio.Estado.OCULTO_REPORTES
                    anuncio.save(update_fields=["estado"])
                messages.success(request, "Reportaste este anuncio.")
            else:
                reporte.delete()
                messages.success(request, "Revertiste tu reporte.")

        if anuncio.estado == Anuncio.Estado.PUBLICADO:
            return redirect("mercadito-detalle", pk=anuncio.pk)
        return redirect("mercadito-listado")


#: Months until fecha_vencimiento, by categoria (MV3-c, MV3-d). Evento
#: (MV3-e) doesn't fit this pattern at all — it has no periodic
#: re-verification, and stays visible until the event's own date instead —
#: so it's handled as its own branch in form_valid, not added here.
MESES_VENCIMIENTO_POR_CATEGORIA = {
    Anuncio.Categoria.ARTICULO: 3,
    Anuncio.Categoria.SERVICIO: 12,
}


class PublicarAnuncioView(AlphaGatedMixin, LoginRequiredMixin, FormView):
    """Publish form for a new Anuncio: Artículo (MV3-c), Servicio (MV3-d)
    and Evento (MV3-e), all via AnuncioForm. Redirects back to itself:
    there's no listing/detail page to send someone to yet (MV2-b, MV4-a)."""

    template_name = "mercadito/publicar.html"
    form_class = AnuncioForm
    success_url = reverse_lazy("mercadito-publicar")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        hoy = timezone.now().date()
        categoria = form.cleaned_data["categoria"]
        es_evento = categoria == Anuncio.Categoria.EVENTO
        # An Evento has no periodic re-verification and stays visible
        # until its own date, rather than expiring N months after
        # publication like MESES_VENCIMIENTO_POR_CATEGORIA (MV3-e).
        fecha_vencimiento = (
            form.cleaned_data["fecha_evento"]
            if es_evento
            else add_months(hoy, MESES_VENCIMIENTO_POR_CATEGORIA[categoria])
        )

        with transaction.atomic():
            # AnuncioForm.clean() already checked MAX_ANUNCIOS_PUBLICADOS,
            # but without a lock, two concurrent submissions from the same
            # provider could both pass that check before either INSERT
            # lands (TOCTOU) and together exceed the limit. Locking the
            # provider's own row serializes that — a no-op on SQLite
            # (dev/tests), a real lock on Postgres (production).
            get_user_model().objects.select_for_update().get(
                pk=self.request.user.pk
            )
            publicados = Anuncio.objects.filter(
                proveedor=self.request.user, estado=Anuncio.Estado.PUBLICADO
            ).count()
            if publicados >= settings.MAX_ANUNCIOS_PUBLICADOS:
                form.add_error(
                    None,
                    "Alcanzaste el límite de "
                    f"{settings.MAX_ANUNCIOS_PUBLICADOS} anuncios "
                    "publicados. Podés archivar anuncios para publicar "
                    "más.",
                )
                return self.form_invalid(form)

            anuncio = Anuncio.objects.create(
                proveedor=self.request.user,
                categoria=categoria,
                titulo=form.cleaned_data["titulo"],
                descripcion=form.cleaned_data["descripcion"],
                precio=form.cleaned_data["precio"],
                fecha_evento=form.cleaned_data["fecha_evento"],
                hora_evento=form.cleaned_data["hora_evento"],
                lugar_evento=form.cleaned_data["lugar_evento"],
                incluir_direccion=form.cleaned_data["incluir_direccion"],
                calle=form.cleaned_data["calle"],
                numero_casa=form.cleaned_data["numero_casa"],
                usar_numero_perfil=form.cleaned_data["usar_numero_perfil"],
                numero_telefono=form.cleaned_data["numero_telefono"],
                fecha_verificacion=hoy,
                fecha_vencimiento=fecha_vencimiento,
            )
            for foto in form.cleaned_data["fotos"]:
                FotoAnuncio.objects.create(anuncio=anuncio, imagen=foto)

        messages.success(self.request, "Tu anuncio fue publicado.")
        return super().form_valid(form)


class EditarAnuncioView(AlphaGatedMixin, LoginRequiredMixin, UpdateView):
    """Edit form for an existing Anuncio (MV5-b): the same AnuncioForm as
    publishing, bound to an instance instead. AnuncioForm.__init__ locks
    categoría (disabled, so a tampered POST can't change it either); fotos
    stays editable, but a plain file input can't show what's already
    there, so submitting any files replaces the whole existing set rather
    than adding to it — see form_valid and AnuncioForm.clean_fotos.

    fecha_verificacion/fecha_vencimiento are untouched by an edit: they
    were never AnuncioForm fields, so ModelForm.save() leaves them as
    they were, satisfying "editar un anuncio no modifica su fecha de
    vencimiento" without any special-casing here.

    get_queryset restricts to the requester's own anuncios — UpdateView's
    get_object() 404s if the pk doesn't match a row in it, same
    "don't leak existence" rationale as the rest of mercadito."""

    model = Anuncio
    form_class = AnuncioForm
    template_name = "mercadito/editar.html"

    def get_queryset(self):
        return Anuncio.objects.filter(proveedor=self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        fotos = form.cleaned_data["fotos"]
        with transaction.atomic():
            response = super().form_valid(form)
            # Empty submission (the common case) means "leave the fotos
            # alone" — only touch them when something was actually
            # uploaded, replacing the old set wholesale (see class
            # docstring).
            if fotos:
                self.object.fotos.all().delete()
                for foto in fotos:
                    FotoAnuncio.objects.create(anuncio=self.object, imagen=foto)
        return response

    def get_success_url(self):
        messages.success(self.request, "Tu anuncio fue actualizado.")
        return reverse("mercadito-detalle", args=[self.object.pk])


class ArchivarAnuncioView(AlphaGatedMixin, LoginRequiredMixin, View):
    """Archives one of the resident's own anuncios (MV5-c): a plain form
    POST — the two-step confirm is handled client-side in
    static/js/mercadito.js, the same data-confirming/text-swap pattern
    calendario.js uses for its own delete buttons, just submitting a
    real form on the second click instead of a fetch() (mercadito has no
    AJAX/SPA layer to update in place, unlike the calendar).

    Only available from publicado/vencido — not oculto_reportes, which
    stays pending an administrator's review instead of the proveedor
    routing around it by archiving. That also keeps "an archivado
    anuncio was never oculto_reportes" true by construction, which is
    what makes ReactivarAnuncioView never need to special-case it.

    Redirects back to the tab the request came from (a hidden form
    field), since the archived row just left whichever tab it was in."""

    def post(self, request, pk):
        anuncio = get_object_or_404(Anuncio, pk=pk, proveedor=request.user)
        if anuncio.estado not in (
            Anuncio.Estado.PUBLICADO,
            Anuncio.Estado.VENCIDO,
        ):
            raise Http404

        anuncio.estado = Anuncio.Estado.ARCHIVADO
        anuncio.save(update_fields=["estado"])
        messages.success(request, "Tu anuncio fue archivado.")

        valores_validos = {valor for valor, _ in MIS_ANUNCIOS_TABS}
        tab = request.POST.get("tab")
        tab = tab if tab in valores_validos else "publicados"
        return redirect(f"{reverse('mercadito-mis-anuncios')}?tab={tab}")


class ReactivarAnuncioView(AlphaGatedMixin, LoginRequiredMixin, View):
    """Reactivates one of the resident's own archivado anuncios (MV5-c):
    back to publicado, with a fresh fecha_verificacion/fecha_vencimiento
    (the same recompute PublicarAnuncioView does for a brand-new anuncio).

    Respects MAX_ANUNCIOS_PUBLICADOS (MV3-g) under the same
    select_for_update lock PublicarAnuncioView uses against the same
    TOCTOU; an Evento whose fecha_evento already passed can't be
    reactivated either — both checked via Anuncio.puede_reactivarse, so
    "Mis anuncios" shows/hides the button consistent with what this view
    will actually allow. Both are reported with an error message rather
    than a 404, since the button itself was legitimately shown (or
    legitimately clickable at the time the page was rendered) — only a
    non-archivado or someone-else's anuncio 404s."""

    def post(self, request, pk):
        with transaction.atomic():
            anuncio = get_object_or_404(
                Anuncio.objects.select_for_update(),
                pk=pk,
                proveedor=request.user,
            )
            if anuncio.estado != Anuncio.Estado.ARCHIVADO:
                raise Http404

            archivados_url = (
                f"{reverse('mercadito-mis-anuncios')}?tab=archivados"
            )
            if not anuncio.puede_reactivarse:
                messages.error(
                    request,
                    "La fecha del evento ya pasó: no se puede reactivar.",
                )
                return redirect(archivados_url)

            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            publicados = Anuncio.objects.filter(
                proveedor=request.user, estado=Anuncio.Estado.PUBLICADO
            ).count()
            if publicados >= settings.MAX_ANUNCIOS_PUBLICADOS:
                messages.error(
                    request,
                    "Alcanzaste el límite de "
                    f"{settings.MAX_ANUNCIOS_PUBLICADOS} anuncios "
                    "publicados. Archivá otro para poder reactivar este.",
                )
                return redirect(archivados_url)

            hoy = timezone.now().date()
            if anuncio.categoria == Anuncio.Categoria.EVENTO:
                fecha_vencimiento = anuncio.fecha_evento
            else:
                fecha_vencimiento = add_months(
                    hoy, MESES_VENCIMIENTO_POR_CATEGORIA[anuncio.categoria]
                )
            anuncio.estado = Anuncio.Estado.PUBLICADO
            anuncio.fecha_verificacion = hoy
            anuncio.fecha_vencimiento = fecha_vencimiento
            anuncio.save(
                update_fields=[
                    "estado",
                    "fecha_verificacion",
                    "fecha_vencimiento",
                ]
            )

        messages.success(request, "Tu anuncio fue reactivado.")
        return redirect(f"{reverse('mercadito-mis-anuncios')}?tab=publicados")


class VerificarAnuncioView(AlphaGatedMixin, LoginRequiredMixin, View):
    """ "Sigue disponible" (MV5-d): resets fecha_verificacion/
    fecha_vencimiento the same way a brand-new publish does, for an
    Artículo/Servicio that's either close to expiring (still publicado)
    or already vencido but still within its grace period (see
    Anuncio.necesita_verificacion, which this reuses so "Mis anuncios"
    shows/hides the banner consistent with what this view will allow —
    an Evento or one past its grace period both 404).

    A vencido anuncio also flips back to publicado — it's the only way
    for a resident to undo an expiry themselves (reactivating via
    Archivado goes through MV5-c's separate Archivar/Reactivar cycle
    instead) — so it respects MAX_ANUNCIOS_PUBLICADOS (MV3-g) under the
    same select_for_update lock PublicarAnuncioView/ReactivarAnuncioView
    use, same as a real reactivation; a still-publicado anuncio was
    never going to change its own count, so it skips that check."""

    def post(self, request, pk):
        with transaction.atomic():
            anuncio = get_object_or_404(
                Anuncio.objects.select_for_update(),
                pk=pk,
                proveedor=request.user,
            )
            if not anuncio.necesita_verificacion:
                raise Http404

            estaba_vencido = anuncio.estado == Anuncio.Estado.VENCIDO
            if estaba_vencido:
                get_user_model().objects.select_for_update().get(
                    pk=request.user.pk
                )
                publicados = Anuncio.objects.filter(
                    proveedor=request.user, estado=Anuncio.Estado.PUBLICADO
                ).count()
                if publicados >= settings.MAX_ANUNCIOS_PUBLICADOS:
                    messages.error(
                        request,
                        "Alcanzaste el límite de "
                        f"{settings.MAX_ANUNCIOS_PUBLICADOS} anuncios "
                        "publicados. Archivá otro para poder reactivar "
                        "este.",
                    )
                    return redirect(
                        f"{reverse('mercadito-mis-anuncios')}?tab=inactivos"
                    )

            hoy = timezone.now().date()
            anuncio.fecha_verificacion = hoy
            anuncio.fecha_vencimiento = add_months(
                hoy, MESES_VENCIMIENTO_POR_CATEGORIA[anuncio.categoria]
            )
            update_fields = ["fecha_verificacion", "fecha_vencimiento"]
            if estaba_vencido:
                anuncio.estado = Anuncio.Estado.PUBLICADO
                update_fields.append("estado")
            anuncio.save(update_fields=update_fields)

        fecha_vencimiento = date_format(anuncio.fecha_vencimiento)
        if estaba_vencido:
            messages.success(
                request,
                "¡Listo! Tu anuncio volvió a publicarse y vence el "
                f"{fecha_vencimiento}.",
            )
        else:
            messages.success(
                request,
                f"¡Listo! Verificamos tu anuncio, ahora vence el "
                f"{fecha_vencimiento}.",
            )
        return redirect(f"{reverse('mercadito-mis-anuncios')}?tab=publicados")
