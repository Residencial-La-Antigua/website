document.addEventListener('DOMContentLoaded', function () {
  // Same two-step pattern as calendario.js's setUpTwoStepDeleteButton: a
  // first click arms confirmation (swaps in confirmText), a second
  // click actually runs onConfirmed. Here onConfirmed submits a real
  // form instead of calling fetch(), since this page has no AJAX/SPA
  // layer to update in place afterward.
  function setUpTwoStepConfirmButton(button, confirmText, onConfirmed) {
    if (!button) return;
    button.addEventListener('click', function () {
      if (button.dataset.confirming !== 'true') {
        button.dataset.confirming = 'true';
        button.classList.add('is-confirming');
        button.textContent = confirmText;
        return;
      }
      onConfirmed();
    });
  }

  var categoriaRadios = document.querySelectorAll('input[name="categoria"]');
  var fieldGroups = document.querySelectorAll('[data-categoria-fields]');

  function syncCategoriaFields() {
    if (!categoriaRadios.length) return;
    var checked = document.querySelector('input[name="categoria"]:checked');
    if (!checked) return;
    var selected = checked.value;
    fieldGroups.forEach(function (group) {
      group.hidden = group.dataset.categoriaFields !== selected;
    });
  }

  categoriaRadios.forEach(function (radio) {
    radio.addEventListener('change', function () {
      categoriaRadios.forEach(function (otro) {
        otro
          .closest('.categoria-pill')
          .classList.toggle('is-active', otro.checked);
      });
      syncCategoriaFields();
    });
  });
  syncCategoriaFields();

  var incluirDireccion = document.getElementById('id_incluir_direccion');
  var direccionGroup = document.querySelector(
    '[data-incluir-direccion-fields]',
  );

  function syncDireccionFields() {
    if (!incluirDireccion || !direccionGroup) return;
    direccionGroup.hidden = !incluirDireccion.checked;
  }

  if (incluirDireccion) {
    incluirDireccion.addEventListener('change', syncDireccionFields);
    syncDireccionFields();
  }

  var usarNumeroPerfil = document.getElementById('id_usar_numero_perfil');
  var numeroTelefono = document.getElementById('id_numero_telefono');
  var numeroTelefonoGroup = document.querySelector(
    '[data-usar-numero-perfil-fields]',
  );

  function syncNumeroTelefono() {
    if (!usarNumeroPerfil || !numeroTelefono) return;
    numeroTelefono.disabled = usarNumeroPerfil.checked;
    if (numeroTelefonoGroup) {
      numeroTelefonoGroup.hidden = usarNumeroPerfil.checked;
    }
  }

  if (usarNumeroPerfil && numeroTelefono) {
    usarNumeroPerfil.addEventListener('change', syncNumeroTelefono);
    syncNumeroTelefono();
  }

  var descripcion = document.getElementById('id_descripcion');
  if (descripcion) {
    var maxLength = parseInt(descripcion.getAttribute('maxlength'), 10) || 200;
    var counter = document.createElement('span');
    counter.className = 'helptext';
    counter.id = 'descripcion-counter';
    descripcion.insertAdjacentElement('afterend', counter);

    function syncCounter() {
      counter.textContent = descripcion.value.length + '/' + maxLength;
    }

    descripcion.addEventListener('input', syncCounter);
    syncCounter();
  }

  var fotosInput = document.getElementById('id_fotos');
  var fotoPreviewList = document.getElementById('foto-preview-list');
  var fotoPreviewError = document.getElementById('foto-preview-error');

  if (fotosInput && fotoPreviewList) {
    // input.files can't be mutated directly; rebuilding it via DataTransfer
    // on every change is the standard way to make a native file input
    // additive instead of replacing the selection each time it's reopened.
    var maxFotos = parseInt(fotosInput.dataset.maxFotos, 10) || Infinity;
    var fotosSeleccionadas = [];

    function renderFotoPreview() {
      fotoPreviewList.innerHTML = '';
      fotosSeleccionadas.forEach(function (foto, indice) {
        var item = document.createElement('li');
        item.className = 'foto-preview-item';

        var thumb = document.createElement('img');
        thumb.className = 'foto-preview-item__thumb';
        thumb.src = URL.createObjectURL(foto);
        thumb.alt = '';
        item.appendChild(thumb);

        var nombre = document.createElement('span');
        nombre.className = 'foto-preview-item__nombre';
        nombre.textContent = foto.name;
        item.appendChild(nombre);

        var quitar = document.createElement('button');
        quitar.type = 'button';
        quitar.className = 'foto-preview-item__quitar';
        quitar.textContent = 'Quitar';
        quitar.addEventListener('click', function () {
          fotosSeleccionadas.splice(indice, 1);
          syncFotosInput();
        });
        item.appendChild(quitar);

        fotoPreviewList.appendChild(item);
      });
    }

    function syncFotosInput() {
      var dataTransfer = new DataTransfer();
      fotosSeleccionadas.forEach(function (foto) {
        dataTransfer.items.add(foto);
      });
      fotosInput.files = dataTransfer.files;
      renderFotoPreview();
    }

    fotosInput.addEventListener('change', function () {
      var nuevas = Array.from(fotosInput.files);
      var espacioDisponible = Math.max(maxFotos - fotosSeleccionadas.length, 0);

      if (nuevas.length > espacioDisponible) {
        fotoPreviewError.textContent =
          'Podés subir como máximo ' + maxFotos + ' fotos.';
        fotoPreviewError.hidden = false;
        nuevas = nuevas.slice(0, espacioDisponible);
      } else {
        fotoPreviewError.hidden = true;
      }

      fotosSeleccionadas = fotosSeleccionadas.concat(nuevas);
      syncFotosInput();
    });
  }

  var fotoPrincipal = document.getElementById('detalle-foto-principal');
  var miniaturas = document.querySelectorAll('.detalle-anuncio__miniatura');

  if (fotoPrincipal && miniaturas.length) {
    miniaturas.forEach(function (miniatura) {
      miniatura.addEventListener('click', function () {
        fotoPrincipal.src = miniatura.dataset.fotoSrc;
        miniaturas.forEach(function (otra) {
          otra.classList.toggle('is-active', otra === miniatura);
        });
      });
    });
  }

  var reportarBtn = document.getElementById('reportar-btn');
  var reportarForm = document.getElementById('reportar-form');

  if (reportarBtn && reportarForm) {
    if (reportarBtn.dataset.reportado === 'true') {
      // Revertir reporte needs no confirmation (MV4-d).
      reportarBtn.addEventListener('click', function () {
        reportarForm.submit();
      });
    } else {
      setUpTwoStepConfirmButton(reportarBtn, 'Confirmar reporte', function () {
        reportarForm.submit();
      });
    }
  }

  document.querySelectorAll('.archivar-btn').forEach(function (archivarBtn) {
    setUpTwoStepConfirmButton(archivarBtn, 'Confirmar archivado', function () {
      archivarBtn.closest('form').submit();
    });
  });
});
