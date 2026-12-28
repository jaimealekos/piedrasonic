/* Lo que el JavaScript añade. Nada de esto es imprescindible: cada cosa de
   aquí tiene ya su formulario en el HTML, y sin este fichero la web entera
   sigue funcionando —recargando la página, que es como funcionaba antes—.

   Lo que hace:
     - buscar canales según se escribe, contra `/?parcial=canales`;
     - abrir un canal sin recargar la lista de al lado (`/canal/N?parcial=ficha`);
     - la hoja flotante de «grabar este programa», con el aviso de solape y la
       estimación de tamaño antes de guardar;
     - el estado en vivo: `/estado` cada 5 s mueve las barras, los MB, el
       piloto REC y el disco;
     - «trayendo la lista»: mientras el panel la suelta a goteo, el contador
       sube solo y al terminar la lista se repinta sin recargar;
     - las estrellas de favoritos, sin recargar;
     - confirmar en un diálogo antes de parar una grabación;
     - probar la cuenta y el aviso desde Opciones sin salir de la página;
     - el explorador de carpetas;
     - si «Abrir en VLC» no abre nada en Windows, enseñar la descarga del `.reg`
       que asocia `vlc://` con VLC; en iPad e iPhone, usar el enlace propio de
       VLC para iOS y, si no se abre, enseñar la App Store;
     - `/` para saltar al buscador, `Esc` para cerrar.

   Reglas de la casa aquí dentro: el testigo CSRF se saca de `<meta
   name="csrf">` y viaja en la cabecera `X-CSRF`; se pide JSON con `Accept`;
   y ante cualquier fallo se deja que el navegador haga lo de siempre en vez
   de dejar la página a medias. */

(function () {
  "use strict";

  var CSRF = (document.querySelector('meta[name="csrf"]') || {}).content || "";

  function cabeceras(extra) {
    var h = { "Accept": "application/json", "X-CSRF": CSRF };
    for (var k in (extra || {})) h[k] = extra[k];
    return h;
  }

  function enviar(url, datos) {
    /* Un POST como el del formulario, pero pidiendo JSON. Se manda el mismo
       cuerpo `application/x-www-form-urlencoded` que mandaría el navegador:
       así el servidor no distingue, y las dos formas no se separan. */
    var cuerpo = new URLSearchParams(datos || {});
    cuerpo.set("csrf", CSRF);
    return fetch(url, {
      method: "POST",
      headers: cabeceras({ "Content-Type": "application/x-www-form-urlencoded" }),
      body: cuerpo.toString(),
      credentials: "same-origin"
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (datos) {
        return { ok: r.ok, codigo: r.status, datos: datos };
      });
    });
  }

  function pedirJSON(url) {
    return fetch(url, { headers: cabeceras(), credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); });
  }

  // ---- avisos flotantes ------------------------------------------------

  function avisar(texto, tipo) {
    var caja = document.getElementById("avisos");
    if (!caja) return;
    var el = document.createElement("div");
    el.className = "aviso-flotante" + (tipo ? " " + tipo : "");
    el.textContent = texto;
    caja.appendChild(el);
    setTimeout(function () {
      el.classList.add("yendose");
      setTimeout(function () { el.remove(); }, 220);
    }, 4000);
  }

  // ---- logos que no llegan ---------------------------------------------

  /* Un panel con los logos rotos deja el icono de imagen partida en cada
     fila, tapando la inicial que hay debajo. En CSS no hay forma de saber que
     una imagen falló, así que se quita aquí. Sin JavaScript se ve el icono
     roto, que es lo único que se puede ofrecer. */
  function quitaLogosRotos(raiz) {
    (raiz || document).querySelectorAll(".canal-logo img, .ficha-cabecera img")
      .forEach(function (img) {
        // `complete` sin `naturalWidth` es una imagen que ya falló: pasa
        // siempre con la caché negativa del proxy, que contesta el 404 antes
        // de que este fichero llegue a registrar el manejador de abajo.
        if (img.complete && !img.naturalWidth) img.remove();
      });
  }

  document.addEventListener("error", function (ev) {
    var img = ev.target;
    if (img.tagName === "IMG" && img.closest(".canal-logo, .ficha-cabecera")) {
      img.remove();
    }
  }, true);

  // Y al revés: el logo que sí llega tapa la inicial que había debajo.
  document.addEventListener("load", function (ev) {
    var img = ev.target;
    if (img.tagName === "IMG" && img.parentElement &&
        img.parentElement.classList.contains("canal-logo")) {
      img.parentElement.classList.add("cargado");
    }
  }, true);

  function marcaLogosPuestos(raiz) {
    (raiz || document).querySelectorAll(".canal-logo img").forEach(function (img) {
      if (img.complete && img.naturalWidth) img.parentElement.classList.add("cargado");
    });
  }

  quitaLogosRotos();
  marcaLogosPuestos();

  // ---- utilidades de tiempo -------------------------------------------

  function dosCifras(n) { return (n < 10 ? "0" : "") + n; }

  function horaDe(ts) {
    var d = new Date(ts * 1000);
    return dosCifras(d.getHours()) + ":" + dosCifras(d.getMinutes());
  }

  function fechaISO(ts) {
    var d = new Date(ts * 1000);
    return d.getFullYear() + "-" + dosCifras(d.getMonth() + 1) + "-" + dosCifras(d.getDate());
  }

  function tamano(bytes) {
    if (!bytes) return "0\u00a0MB";
    if (bytes >= 1024 * 1024 * 1024) return (bytes / 1073741824).toFixed(2) + "\u00a0GB";
    return (bytes / 1048576).toFixed(1) + "\u00a0MB";
  }

  // ---- barras de progreso, moviéndose solas ----------------------------

  function moverProgresos() {
    var ahora = Date.now() / 1000;
    document.querySelectorAll(".progreso[data-inicio-ts]").forEach(function (barra) {
      var ini = parseFloat(barra.dataset.inicioTs);
      var fin = parseFloat(barra.dataset.finTs);
      if (!(fin > ini)) return;
      var p = Math.max(0, Math.min(100, (ahora - ini) / (fin - ini) * 100));
      var i = barra.querySelector("i");
      if (i) i.style.setProperty("--p", p.toFixed(1) + "%");
    });
  }
  setInterval(moverProgresos, 10000);

  // ---- estado en vivo ---------------------------------------------------

  var pidiendoEstado = false;

  function refrescarEstado() {
    if (pidiendoEstado || document.hidden) return;
    pidiendoEstado = true;
    pedirJSON("/estado").then(function (e) {
      pidiendoEstado = false;
      var grabando = (e.grabando || []).length;

      document.body.dataset.grabando = String(grabando);
      document.querySelectorAll("[data-rec-cuenta]").forEach(function (el) {
        el.textContent = String(grabando);
        if (el.hasAttribute("hidden") !== !grabando) el.hidden = !grabando;
      });

      if (e.disco && e.disco.total_bytes) {
        var libre = e.disco.libre_bytes / 1073741824;
        var total = e.disco.total_bytes / 1073741824;
        var b = document.querySelector("[data-disco-libre]");
        if (b) b.textContent = libre >= 1024 ? (libre / 1024).toFixed(2) + " TB"
                                             : Math.round(libre) + "\u00a0GB";
        var caja = document.querySelector("[data-disco] .progreso i");
        if (caja) caja.style.setProperty("--p", (100 - libre / total * 100).toFixed(1) + "%");
      }
      pintaCatchup(e.catchup);

      // Los MB y los cortes de cada tarjeta en vivo. Si aparece o desaparece
      // una grabación, se recarga: la tarjeta entera la pinta el servidor y
      // no vale la pena tener dos sitios que sepan cómo es.
      var tarjetas = document.querySelectorAll(".en-vivo[data-id]");
      if (document.querySelector("[data-en-vivo]") && tarjetas.length !== grabando) {
        return location.reload();
      }
      (e.grabando || []).forEach(function (t) {
        var tarjeta = document.querySelector('.en-vivo[data-id="' + CSS.escape(t.id) + '"]');
        if (!tarjeta) return;
        // Mientras el canal no dé señal, el hueco de «Grabado» dice que no
        // la hay y cuántas veces se ha intentado: un «0 MB» quieto se lee como
        // «acaba de empezar» y puede llevar media hora peleándose.
        var mb = tarjeta.querySelector("[data-vivo-bytes]");
        var rotulo = tarjeta.querySelector("[data-vivo-rotulo]");
        var hueco = mb ? mb.parentElement : null;
        if (t.primer_byte_ts) {
          if (mb) mb.textContent = tamano(t.bytes);
          if (rotulo) rotulo.textContent = "Grabado";
          if (hueco) hueco.classList.remove("sin-senal");
        } else {
          if (mb) mb.textContent = t.intentos
            ? t.intentos + " intento" + (t.intentos === 1 ? "" : "s") : "…";
          if (rotulo) rotulo.textContent = "Sin señal";
          if (hueco) hueco.classList.add("sin-senal");
        }
        var cortes = tarjeta.querySelector("[data-vivo-cortes]");
        if (cortes) cortes.textContent = String(t.cortes || 0);
      });
      moverProgresos();
      pintaTrayendo(e.catalogo);
    }).catch(function () { pidiendoEstado = false; });
  }

  // ---- catch-up ---------------------------------------------------------

  function velocidadCatchup(bps) {
    if (!bps || bps <= 0) return "0.0\u00a0MB/s";
    if (bps >= 1073741824) return (bps / 1073741824).toFixed(2) + "\u00a0GB/s";
    if (bps >= 1048576) return (bps / 1048576).toFixed(1) + "\u00a0MB/s";
    if (bps >= 1024) return Math.round(bps / 1024) + "\u00a0kB/s";
    return Math.round(bps) + "\u00a0B/s";
  }

  function etaCatchup(seg) {
    if (seg === null || seg === undefined) return "—";
    var total = Math.ceil(Math.max(0, seg));
    if (total < 60) return total + "\u00a0s";
    if (total < 3600) return Math.floor(total / 60) + "\u00a0min\u00a0" + (total % 60) + "\u00a0s";
    return Math.floor(total / 3600) + "\u00a0h\u00a0" +
      Math.floor((total % 3600) / 60) + "\u00a0min";
  }

  // Cuándo se pidió la descarga al navegador (ms); 0 si no hay ninguna pedida.
  var pedidaAlNavegador = 0;

  // Tras un error, la página es la respuesta de un POST y recargarla lo
  // repetiría: en ese caso se vuelve al cuadrante con la misma franja.
  function recargaCatchup() {
    var form = document.querySelector("form.catchup-descargar");
    if (location.pathname !== "/catchup/descargar") return location.reload();
    if (!form) return location.replace("/catchup");
    location.replace("/catchup?" + new URLSearchParams({
      canal: form.elements.canal_id.value,
      ini: form.elements.ini.value,
      fin: form.elements.fin.value
    }));
  }

  function pintaCatchup(c) {
    var caja = document.querySelector("[data-catchup]");
    if (!caja) return;
    if (c && c.en_curso) {
      var activa = caja.querySelector("[data-dl-activa]");
      if (!activa || activa.dataset.dlId !== c.en_curso.id) {
        if (c.en_curso.modo === "navegador") {
          if (!c.en_curso.entregando) return;
          if (!pintaCatchup._recargando) {
            pintaCatchup._recargando = true;
            setTimeout(recargaCatchup, 1000);
          }
          return;
        }
        if (!pintaCatchup._recargando) {
          pintaCatchup._recargando = true;
          recargaCatchup();
        }
        return;
      }
      var p = c.en_curso.progreso || {};
      var hechos = p.hechos || 0;
      var total = p.total || 0;
      var pct = total ? Math.round(hechos * 100 / total) : 0;
      var pon = function (sel, texto) {
        var el = caja.querySelector(sel);
        if (el) el.textContent = texto;
      };
      pon("[data-dl-pct]", pct + " %");
      var barra = caja.querySelector("[data-dl-barra]");
      if (barra) barra.style.setProperty("--p", pct.toFixed(1) + "%");
      pon("[data-dl-hechos]", hechos + " de " + total);
      pon("[data-dl-hilos]", String(p.hilos || 0));
      pon("[data-dl-vel]", velocidadCatchup(p.velocidad || 0));
      pon("[data-dl-eta]", etaCatchup(p.eta_s));
      pon("[data-dl-bytes]", tamano(p.bytes || 0));
      var velocidades = p.hilos_vel || [];
      for (var i = 1; i <= 4; i++) {
        var valor = (i - 1) < velocidades.length
          ? velocidadCatchup(velocidades[i - 1]) : "—";
        pon('[data-dl-hilo-vel="' + i + '"]', valor);
      }
      if (c.en_curso.estado === "cancelando") {
        var cancelar = caja.querySelector("[data-dl-cancelar]");
        if (cancelar) {
          cancelar.disabled = true;
          cancelar.textContent = "Cancelando…";
          cancelar.setAttribute("aria-busy", "true");
        }
      }
    } else if ((!c || !c.en_curso) && caja.querySelector("[data-dl-activa]")) {
      if (!pintaCatchup._recargando) {
        pintaCatchup._recargando = true;
        recargaCatchup();
      }
    } else if (pedidaAlNavegador && Date.now() - pedidaAlNavegador > 3000) {
      // Tan corta que empezó y acabó entre dos consultas: enseñar el resultado.
      pedidaAlNavegador = 0;
      setTimeout(recargaCatchup, 1000);
    }
  }

  // ---- «trayendo la lista»: al día solo, sin recargar --------------------

  document.addEventListener("submit", function (ev) {
    /* «Actualizar lista» sin que parpadee la página: se manda el POST por
       detrás y el panel aparece en el sitio. Sin JavaScript, el formulario
       hace lo de siempre —enviar y recargar—, que también funciona. */
    var form = ev.target.closest("form.recarga");
    if (!form || document.querySelector("[data-trayendo]")) return;
    ev.preventDefault();
    var boton = form.querySelector("button");
    if (boton) boton.disabled = true;
    enviar(form.action, {}).then(function () {
      if (boton) boton.disabled = false;
      // El panel lo pinta el servidor, no el JavaScript: se pide ese trozo y
      // se pone. Así el marcado vive en un solo sitio y las dos formas —con
      // JS y sin él— no se separan con el tiempo.
      return fetch("/?parcial=trayendo", { credentials: "same-origin" })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          var main = document.getElementById("contenido");
          if (!html.trim() || !main || document.querySelector("[data-trayendo]")) return;
          var molde = document.createElement("div");
          molde.innerHTML = html;
          var panel = molde.firstElementChild;
          if (panel) {
            main.insertBefore(panel, main.firstChild);
            vigilaTrayendo();
          }
          refrescarEstado();
        });
    }).catch(function () {
      if (boton) boton.disabled = false;
      form.submit();          // sin red para el fetch, que lo haga el navegador
    });
  });

  function vigilaTrayendo() {
    /* Mientras la lista llega se mira más a menudo que los 5 s de siempre: el
       goteo sube deprisa y un contador que salta cada cinco segundos parece
       atascado. */
    if (vigilaTrayendo._reloj) return;
    vigilaTrayendo._reloj = setInterval(function () {
      if (!document.querySelector("[data-trayendo]")) {
        clearInterval(vigilaTrayendo._reloj);
        vigilaTrayendo._reloj = null;
        return;
      }
      refrescarEstado();
    }, 2000);
  }

  function pintaTrayendo(cat) {
    /* La lista del panel llega a goteo y tarda cerca de un minuto. Mientras
       llega, este panel enseña cuántos canales van entrando; cuando termina,
       la lista de al lado se repinta sola y el panel se va. Antes, todo lo que
       se decía era «recarga esta página en un rato». */
    var caja = document.querySelector("[data-trayendo]");
    if (!cat) return;

    if (cat.en_marcha) {
      if (!caja) {
        // Empezó desde otra pestaña, o solo al arrancar: se recarga una vez
        // para que el panel aparezca, y a partir de ahí ya se mantiene aquí.
        if (document.querySelector(".vista-canales")) location.reload();
        return;
      }
      ponTexto(caja, "[data-trayendo-canales]", cat.canales);
      ponTexto(caja, "[data-trayendo-grupos]", cat.grupos);
      var barra = caja.querySelector(".trayendo-barra i");
      if (barra && cat.referencia) {
        var pct = Math.min(100, cat.canales * 100 / cat.referencia);
        barra.style.setProperty("--p", pct.toFixed(1) + "%");
      }
      return;
    }

    // Ya no está en marcha. Si teníamos el panel delante, es que acaba de
    // terminar: se repinta la lista y el panel se va con su transición.
    if (caja) terminaTrayendo(caja, cat);
  }

  function ponTexto(caja, sel, valor) {
    /* Nombre largo a propósito: hay otra `pon` más abajo, para los campos del
       formulario de tarea, y en el mismo ámbito la segunda machacaba a la
       primera. El contador de canales se quedaba clavado mientras la barra sí
       se movía, que es de los fallos más difíciles de mirar. */
    var e = caja.querySelector(sel);
    if (e && e.textContent !== String(valor)) e.textContent = String(valor);
  }

  function terminaTrayendo(caja, cat) {
    caja.removeAttribute("data-trayendo");     // que no entre dos veces
    var barra = caja.querySelector(".trayendo-barra i");
    if (barra) barra.style.setProperty("--p", "100%");
    caja.classList.remove("sin-medida");

    if (cat && cat.error) {
      // Si no llegó, el panel no puede desaparecer como si todo hubiera ido
      // bien: se queda diciendo por qué.
      caja.classList.add("fallo");
      var t = caja.querySelector(".trayendo-texto strong");
      if (t) t.textContent = "No se pudo traer la lista";
      var a = caja.querySelector(".trayendo-texto .ayuda");
      if (a) a.textContent = cat.error;
      return;
    }

    recargaLista(function () {
      avisar("lista al día: " + (cat.canales || 0) + " canales", "ok");
      caja.classList.add("se-va");
      setTimeout(function () { caja.remove(); }, 420);
    });
  }

  function recargaLista(alTerminar) {
    /* Repinta la columna de canales con lo que haya ahora, respetando el
       filtro que el usuario tenga puesto. */
    var caja = document.getElementById("lista-canales");
    if (!caja) { if (alTerminar) alTerminar(); return; }
    var b = document.querySelector("[data-buscador]");
    var q = b ? b.value.trim() : "";
    var sel = document.querySelector("[name=grupo]");
    var grupo = sel ? sel.value : "";
    fetch("/?parcial=canales&q=" + encodeURIComponent(q) +
          "&grupo=" + encodeURIComponent(grupo), { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        caja.innerHTML = html;
        quitaLogosRotos(caja);
        marcaLogosPuestos(caja);
        var cuenta = document.querySelector("[data-lista-cuenta]");
        if (cuenta) cuenta.textContent = String(caja.querySelectorAll(".canal").length);
        moverProgresos();
        if (alTerminar) alTerminar();
      })
      .catch(function () { if (alTerminar) alTerminar(); });
  }

  if (document.querySelector(".barra")) {
    setInterval(refrescarEstado, 5000);
    if (document.body.classList.contains("vista-catchup")) {
      setInterval(function () {
        if (document.querySelector("[data-dl-activa]")) refrescarEstado();
      }, 500);
    }
    if (document.querySelector("[data-trayendo]")) vigilaTrayendo();
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) refrescarEstado();
    });
  }

  // ---- catch-up: el selector envía el cuadrante al cambiar ----------------

  document.querySelectorAll("[data-catchup-canal] select").forEach(function (select) {
    select.addEventListener("change", function () {
      if (select.form) select.form.submit();
    });
  });

  // Un segundo envío mientras el panel prepara la descarga al navegador
  // abortaría el primero: se manda una vez y el botón dice que está en ello.
  document.querySelectorAll("form.catchup-descargar").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      if (pedidaAlNavegador) return ev.preventDefault();
      if (!ev.submitter || ev.submitter.value !== "navegador") return;
      pedidaAlNavegador = Date.now();
      ev.submitter.textContent = "Preparando la descarga…";
      ev.submitter.setAttribute("aria-busy", "true");
    });
  });

  // ---- favoritos --------------------------------------------------------

  document.addEventListener("submit", function (ev) {
    var form = ev.target.closest("form.favoritar");
    if (!form) return;
    ev.preventDefault();
    var boton = form.querySelector("button");
    enviar(form.action, {}).then(function (r) {
      if (!r.ok) return avisar("no se pudo cambiar el favorito", "mal");
      var activo = !!r.datos.favorito;
      boton.classList.toggle("activo", activo);
      boton.setAttribute("aria-pressed", activo ? "true" : "false");
      boton.title = activo ? "Quitar de favoritos" : "Marcar como favorito";
    }).catch(function () { form.submit(); });
  });

  // ---- buscar canales según se escribe ---------------------------------

  var buscador = document.querySelector("[data-buscador]");
  if (buscador) {
    var espera = null;
    var ultima = buscador.value;
    buscador.addEventListener("input", function () {
      clearTimeout(espera);
      espera = setTimeout(function () {
        var q = buscador.value.trim();
        if (q === ultima) return;
        ultima = q;
        var grupo = (buscador.form.querySelector("[name=grupo]") || {}).value || "";
        var url = "/?parcial=canales&q=" + encodeURIComponent(q) +
                  "&grupo=" + encodeURIComponent(grupo);
        fetch(url, { credentials: "same-origin" })
          .then(function (r) { return r.text(); })
          .then(function (html) {
            var caja = document.getElementById("lista-canales");
            if (!caja) return;
            caja.innerHTML = html;
            quitaLogosRotos(caja);
            marcaLogosPuestos(caja);
            var cuenta = document.querySelector("[data-lista-cuenta]");
            if (cuenta) cuenta.textContent = String(caja.querySelectorAll(".canal").length);
            var titulo = document.querySelector("[data-lista-titulo]");
            if (titulo && q) titulo.textContent = "Resultados";
            moverProgresos();
            // La dirección acompaña a lo que se ve: recargar o compartir el
            // enlace tiene que dar la misma lista.
            var nueva = q ? "/?q=" + encodeURIComponent(q) : (grupo ? "/?grupo=" + encodeURIComponent(grupo) : "/");
            history.replaceState(null, "", nueva);
          })
          .catch(function () { /* que siga el formulario de siempre */ });
      }, 180);
    });
  }

  // Abrir un canal sin recargar la lista: solo se cambia la tercera columna.
  document.addEventListener("click", function (ev) {
    var enlace = ev.target.closest(".canal-enlace");
    if (!enlace || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button) return;
    var ficha = document.getElementById("ficha");
    var columnas = document.querySelector(".columnas");
    if (!ficha || !columnas) return;
    ev.preventDefault();
    fetch(enlace.href + "?parcial=ficha", { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        ficha.innerHTML = html;
        quitaLogosRotos(ficha);
        columnas.dataset.ficha = "1";
        document.querySelectorAll(".canal.activo").forEach(function (c) {
          c.classList.remove("activo");
        });
        enlace.closest(".canal").classList.add("activo");
        ficha.scrollTop = 0;
        history.pushState(null, "", enlace.href);
        moverProgresos();
      })
      .catch(function () { location.href = enlace.href; });
  });

  window.addEventListener("popstate", function () { location.reload(); });

  // ---- la hoja de «grabar este programa» --------------------------------

  var hoja = document.getElementById("hoja-grabar");

  function campo(form, nombre) { return form.querySelector("[name='" + nombre + "']"); }

  function pon(form, nombre, valor) {
    var c = campo(form, nombre);
    if (c) c.value = valor == null ? "" : valor;
  }

  function abreHoja(li) {
    if (!hoja || typeof hoja.showModal !== "function") return false;
    var form = hoja.querySelector("[data-hoja-form]");
    // Los datos del canal salen del propio programa cuando los trae (la
    // búsqueda de programas) y, si no, de la ficha en la que está.
    var ficha = li.closest(".ficha");
    var canalId = li.dataset.canalId || (ficha && ficha.dataset.canalId) || "";
    var canalNombre = li.dataset.canalNombre || (ficha && ficha.dataset.canalNombre) || "";
    var grupo = li.dataset.grupo || (ficha && ficha.dataset.grupo) || "";
    if (!canalId) return false;

    pon(form, "canal_id", canalId);
    pon(form, "canal_nombre", canalNombre);
    pon(form, "grupo", grupo);
    pon(form, "titulo", li.dataset.titulo || "");
    pon(form, "fecha_inicio", li.dataset.inicio || fechaISO(li.dataset.inicioTs));
    pon(form, "hora_inicio", li.dataset.horaInicio || horaDe(li.dataset.inicioTs));
    pon(form, "fecha_fin", li.dataset.fin || fechaISO(li.dataset.finTs));
    pon(form, "hora_fin", li.dataset.horaFin || horaDe(li.dataset.finTs));
    var confirmar = form.querySelector("[name='confirmar_solape']");
    if (confirmar) confirmar.remove();

    hoja.querySelector("[data-hoja-canal]").textContent = canalNombre;
    hoja.querySelector("[data-hoja-titulo]").textContent = li.dataset.titulo || "Grabar";
    hoja.querySelector("[data-hoja-solapes]").innerHTML = "";
    hoja.querySelector("[data-hoja-guardar]").textContent = "Añadir tarea";
    hoja.querySelector("[data-hoja-guardar]").classList.remove("peligro");
    hoja.querySelector("[data-hoja-guardar]").classList.add("primario");

    document.querySelectorAll(".programa.elegido").forEach(function (o) {
      o.classList.remove("elegido");
    });
    li.classList.add("elegido");

    hoja.showModal();
    avisaSolape(canalId, li.dataset.inicioTs, li.dataset.finTs);
    pinta_estimacion(canalId, li.dataset.finTs - li.dataset.inicioTs);
    return true;
  }

  function avisaSolape(canalId, inicioTs, finTs) {
    /* Se pregunta ANTES de guardar, mientras la hoja está abierta: llegar al
       «no cabe» después de darle a guardar es peor que verlo ya puesto. */
    var caja = hoja.querySelector("[data-hoja-solapes]");
    pedirJSON("/api/solapes?inicio_ts=" + inicioTs + "&fin_ts=" + finTs +
              "&canal_id=" + canalId)
      .then(function (r) {
        if (!r.conflicto || !r.solapes.length) { caja.innerHTML = ""; return; }
        var lineas = r.solapes.map(function (s) {
          return "<li><b>" + escapa(s.canal_nombre || "") + "</b> — " +
                 escapa(s.titulo || "(sin título)") + " <small>" +
                 horaDe(s.inicio_ts) + "–" + horaDe(s.fin_ts) + "</small></li>";
        }).join("");
        caja.innerHTML = '<div class="alerta solape"><p>Se solapa con otra grabación. ' +
          'Con ' + r.max_conexiones + ' conexión' + (r.max_conexiones === 1 ? "" : "es") +
          ', las dos se tirarían la una a la otra.</p><ul>' + lineas + "</ul></div>";
      })
      .catch(function () { caja.innerHTML = ""; });
  }

  function marcaConfirmarSolape() {
    /* La hoja pasa a modo «ya lo sé, hazlo igual»: el envío siguiente lleva el
       `confirmar_solape` que el servidor está esperando. */
    var form = hoja.querySelector("[data-hoja-form]");
    if (!form.querySelector("[name=confirmar_solape]")) {
      var oculto = document.createElement("input");
      oculto.type = "hidden";
      oculto.name = "confirmar_solape";
      oculto.value = "1";
      form.appendChild(oculto);
    }
    var boton = hoja.querySelector("[data-hoja-guardar]");
    boton.textContent = "Guardar de todas formas";
    boton.classList.remove("primario");
    boton.classList.add("peligro");
  }

  function pinta_estimacion(canalId, segundos) {
    var p = hoja.querySelector("[data-hoja-estimacion]");
    if (!p || !(segundos > 0)) return;
    pedirJSON("/api/estimacion?canal_id=" + canalId + "&segundos=" + Math.round(segundos))
      .then(function (r) {
        if (!r.bytes) { p.hidden = true; return; }
        p.textContent = "Ocupará unos " + tamano(r.bytes) + ", por lo que ha " +
                        "venido pesando este canal (" + r.muestras + " muestra" +
                        (r.muestras === 1 ? "" : "s") + ").";
        p.hidden = false;
      })
      .catch(function () { p.hidden = true; });
  }

  function escapa(t) {
    var d = document.createElement("div");
    d.textContent = t;
    return d.innerHTML;
  }

  document.addEventListener("click", function (ev) {
    // Pinchar en cualquier sitio del programa abre la hoja para afinar. El
    // botón «Grabar» NO: ese graba de una vez, y lo lleva el `submit` de
    // abajo. Sin esta excepción el clic burbujeaba hasta aquí, se abría la
    // hoja y el `preventDefault` se cargaba el envío: el botón no grababa
    // nada y siempre salía la ventana.
    var li = ev.target.closest(".programa");
    if (!li || ev.target.closest("a") || ev.target.closest("form.grabar-programa")) return;
    if (abreHoja(li)) ev.preventDefault();
  });

  // El botón «Grabar» de cada programa graba de una vez, con lo que trae
  // puesto: es el caso normal —«esto, tal cual»— y abrir una ventana para
  // volver a decir que sí sobraba. Quien quiera cambiar algo pincha el
  // programa, y ahí sí sale la hoja con todos los campos.
  //
  // La única parada es el solape: si choca con otra grabación, el servidor
  // contesta 409 y entonces sí se abre la hoja, ya con el aviso puesto, para
  // que se pueda confirmar o cambiar la hora.
  document.addEventListener("submit", function (ev) {
    var form = ev.target.closest("form.grabar-programa");
    if (!form) return;
    ev.preventDefault();
    var datos = {};
    new FormData(form).forEach(function (v, k) { datos[k] = v; });
    var boton = form.querySelector("button");
    if (boton) boton.disabled = true;
    enviar("/tareas/nueva", datos).then(function (r) {
      if (boton) boton.disabled = false;
      if (r.ok) {
        avisar(r.datos.repetida ? "esa tarea ya estaba puesta"
                                : "tarea añadida: " + (datos.titulo || "sin título"), "ok");
        refrescarEstado();
        return;
      }
      if (r.codigo === 409) {
        // Choca con otra grabación: aquí sí hay que preguntar. Se abre la hoja
        // —que pinta el aviso con quién choca— ya en modo confirmar, para que
        // un solo clic más baste.
        var li = form.closest(".programa");
        if (li && abreHoja(li)) {
          marcaConfirmarSolape();
          return;
        }
      }
      avisar(r.datos.error || "no se pudo crear la tarea", "mal");
    }).catch(function () {
      if (boton) boton.disabled = false;
      form.submit();          // sin red para el fetch, que lo haga el navegador
    });
  });

  if (hoja) {
    hoja.querySelectorAll("[data-cerrar]").forEach(function (b) {
      b.addEventListener("click", function () { hoja.close(); });
    });
    hoja.querySelector("[data-hoja-form]").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var form = ev.target;
      var datos = {};
      new FormData(form).forEach(function (v, k) { datos[k] = v; });
      enviar("/tareas/nueva", datos).then(function (r) {
        if (r.ok) {
          hoja.close();
          avisar(r.datos.repetida ? "esa tarea ya estaba puesta"
                                  : "tarea añadida: " + (datos.titulo || "sin título"), "ok");
          refrescarEstado();
          return;
        }
        if (r.codigo === 409) {
          // Ya se avisó al abrir; el segundo envío es el que confirma.
          marcaConfirmarSolape();
          return;
        }
        avisar(r.datos.error || "no se pudo crear la tarea", "mal");
      }).catch(function () { form.submit(); });
    });
  }

  // ---- parar o cancelar una grabación: preguntar antes ------------------

  var formPendiente = null;

  document.addEventListener("submit", function (ev) {
    var form = ev.target.closest("form[data-dialogo]");
    if (!form) return;
    var dialogo = document.getElementById(form.dataset.dialogo);
    if (!dialogo || typeof dialogo.showModal !== "function") return;
    ev.preventDefault();
    formPendiente = form;
    dialogo.querySelector("[data-confirmar-titulo]").textContent = form.dataset.titulo || "";
    var detalle = dialogo.querySelector("[data-confirmar-detalle]");
    if (detalle) detalle.textContent = form.dataset.detalle || "";
    dialogo.showModal();
  });

  document.querySelectorAll("dialog[id^='dialogo-']").forEach(function (dialogo) {
    dialogo.querySelectorAll("[data-cerrar]").forEach(function (b) {
      b.addEventListener("click", function () { dialogo.close(); });
    });
    var si = dialogo.querySelector("[data-confirmar-si]");
    if (!si) return;
    si.addEventListener("click", function () {
      if (!formPendiente) return;
      var oculto = document.createElement("input");
      oculto.type = "hidden";
      oculto.name = "confirmar";
      oculto.value = "1";
      formPendiente.appendChild(oculto);
      dialogo.close();
      formPendiente.submit();
    });
  });

  // ---- probar la cuenta y el aviso, sin salir de Opciones ---------------

  document.querySelectorAll("[data-probar]").forEach(function (boton) {
    boton.addEventListener("click", function (ev) {
      ev.preventDefault();
      var que = boton.dataset.probar;
      var salida = document.querySelector('[data-resultado="' + que + '"]');
      var form = boton.form;
      var datos = {};
      new FormData(form).forEach(function (v, k) { datos[k] = v; });
      boton.disabled = true;
      if (salida) { salida.textContent = "probando…"; salida.className = "resultado-prueba"; }
      enviar(boton.formAction, datos).then(function (r) {
        boton.disabled = false;
        if (!salida) return;
        if (r.datos.ok) {
          var c = r.datos.cuenta;
          var texto = r.datos.mensaje || "Cuenta activa";
          if (c) {
            if (c.caduca_ts) texto += " · caduca el " + new Date(c.caduca_ts * 1000).toLocaleDateString();
            if (c.max_conexiones != null) {
              texto += " · " + c.max_conexiones + " conexiones";
              if (c.activas != null) texto += " (" + c.activas + " activa" + (c.activas === 1 ? "" : "s") + ")";
            }
          }
          salida.textContent = texto;
          salida.className = "resultado-prueba ok";
        } else {
          salida.textContent = r.datos.error || "no se pudo probar";
          salida.className = "resultado-prueba mal";
        }
      }).catch(function () {
        boton.disabled = false;
        form.submit();
      });
    });
  });

  // ---- el índice de Opciones: marca la sección que se está leyendo ------

  var secciones = Array.from(document.querySelectorAll(".aj-grupo"));
  if (secciones.length) {
    var enlacesIndice = document.querySelectorAll(".aj-indice a");
    var LINEA_LECTURA = 140;                // px desde arriba, ya bajo la barra
    var marcaSeccion = function () {
      var actual = secciones.filter(function (s) {
        return s.getBoundingClientRect().top < LINEA_LECTURA;
      }).pop() || secciones[0];
      // Al fondo, la última: puede ser tan corta que nunca llegue arriba.
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2) {
        actual = secciones[secciones.length - 1];
      }
      enlacesIndice.forEach(function (a) {
        if (a.hash === "#" + actual.id) a.setAttribute("aria-current", "true");
        else a.removeAttribute("aria-current");
      });
    };
    window.addEventListener("scroll", marcaSeccion, { passive: true });
    window.addEventListener("resize", marcaSeccion);
    marcaSeccion();
  }

  // ---- el explorador de carpetas ---------------------------------------

  document.querySelectorAll(".elegir-carpeta").forEach(function (boton) {
    boton.hidden = false;                   // hay JS: se puede ofrecer
    boton.addEventListener("click", function () { abreExplorador(boton); });
  });

  function abreExplorador(boton) {
    var caja = boton.closest(".carpeta");
    var campoRuta = caja.querySelector("input[type=text]");
    var panel = caja.querySelector(".explorador");
    if (panel) { panel.remove(); return; }  // segundo clic: se cierra

    panel = document.createElement("div");
    panel.className = "explorador";
    panel.innerHTML = '<div class="explorador-ruta"></div>' +
                      '<ul class="explorador-lista"><li class="ayuda">Cargando…</li></ul>' +
                      '<div class="explorador-pie">' +
                      '<button type="button" class="usar">Usar esta carpeta</button> ' +
                      '<button type="button" class="sutil cerrar-exp">Cerrar</button>' +
                      '<span class="ayuda aviso-escritura"></span></div>';
    caja.appendChild(panel);

    var aqui = null;

    function pinta(datos) {
      aqui = datos.ruta;
      panel.querySelector(".explorador-ruta").textContent = datos.error ? datos.error : datos.ruta;

      var lista = panel.querySelector(".explorador-lista");
      lista.innerHTML = "";

      (datos.raices || []).forEach(function (raiz) {
        var li = document.createElement("li");
        li.className = "raiz";
        li.textContent = raiz === "/" ? "/  (todo el disco)" : raiz;
        li.addEventListener("click", function () { carga(raiz); });
        lista.appendChild(li);
      });

      if (datos.padre) {
        var arriba = document.createElement("li");
        arriba.className = "arriba";
        arriba.textContent = "⬑ subir a " + datos.padre;
        arriba.addEventListener("click", function () { carga(datos.padre); });
        lista.appendChild(arriba);
      }

      (datos.carpetas || []).forEach(function (c) {
        var li = document.createElement("li");
        li.textContent = c.nombre;
        li.addEventListener("click", function () { carga(c.ruta); });
        lista.appendChild(li);
      });

      if (!(datos.carpetas || []).length && !datos.error) {
        var vacio = document.createElement("li");
        vacio.className = "ayuda";
        vacio.textContent = "(no hay carpetas dentro)";
        lista.appendChild(vacio);
      }

      var aviso = panel.querySelector(".aviso-escritura");
      var usar = panel.querySelector(".usar");
      if (datos.error) {
        aviso.textContent = "";
        usar.disabled = true;
      } else if (datos.escribible) {
        aviso.textContent = "";
        usar.disabled = false;
      } else {
        aviso.textContent = "aquí no se puede escribir";
        usar.disabled = true;
      }
    }

    function carga(ruta) {
      fetch("/carpetas?ruta=" + encodeURIComponent(ruta), { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(pinta)
        .catch(function () {
          panel.querySelector(".explorador-ruta").textContent = "no se pudo leer la carpeta";
        });
    }

    panel.querySelector(".usar").addEventListener("click", function () {
      if (aqui) campoRuta.value = aqui;
      panel.remove();
    });
    panel.querySelector(".cerrar-exp").addEventListener("click", function () { panel.remove(); });

    carga(campoRuta.value.trim());
  }

  // ---- copiar enlace directo ---------------------------------------------
  document.querySelectorAll("[data-copiar]").forEach(function (boton) {
    boton.addEventListener("click", function () {
      var campo = document.getElementById(boton.dataset.copiar);
      if (!campo) return;
      function hecho() { avisar("Enlace copiado", "ok"); }
      function selecciona() { campo.focus(); campo.select(); }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(campo.value).then(hecho, function () {
          selecciona();
          try { document.execCommand("copy"); hecho(); } catch (e) {}
        });
      } else {
        selecciona();
        try { document.execCommand("copy"); hecho(); } catch (e) {}
      }
    });
  });

  // ---- «Abrir en VLC»: enlace de iOS y ayuda si no salta a VLC -------------
  (function () {
    var ESPERA_MS = 1400;
    var temporizador = null;
    var agente = navigator.userAgent || "";
    // Safari de iPad se presenta como un Mac; solo lo delata la pantalla táctil.
    var esIOS = /iPad|iPhone|iPod/.test(agente) ||
      (/Macintosh/.test(agente) && navigator.maxTouchPoints > 1);
    var ayuda = esIOS ? "[data-vlc-ios]"
      : /Windows/i.test(agente) ? "[data-vlc-asociar]" : null;
    document.addEventListener("click", function (ev) {
      var enlace = ev.target.closest("[data-vlc]");
      if (!enlace) return;
      var href = enlace.getAttribute("href");
      if (esIOS && href.indexOf("vlc://") === 0) {
        enlace.setAttribute("href", "vlc-x-callback://x-callback-url/stream?url=" +
          encodeURIComponent(href.slice("vlc://".length)));
      }
      var caja = ayuda && document.querySelector(ayuda);
      if (!caja) return;
      caja.hidden = true;
      if (temporizador) clearTimeout(temporizador);
      var salio = false;
      function salida() {
        if (document.hidden || !document.hasFocus()) salio = true;
      }
      window.addEventListener("blur", salida);
      document.addEventListener("visibilitychange", salida);
      temporizador = setTimeout(function () {
        window.removeEventListener("blur", salida);
        document.removeEventListener("visibilitychange", salida);
        temporizador = null;
        if (!salio) caja.hidden = false;
      }, ESPERA_MS);
    });
  })();

  // ---- atajos de teclado ------------------------------------------------

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) {
      var b = document.querySelector("[data-buscador]") || document.querySelector('input[type="search"]');
      if (b) { ev.preventDefault(); b.focus(); b.select(); }
    }
  });

  moverProgresos();

  // ---- reproductor de grabaciones ----------------------------------------
  (function vigilaPlayer() {
    var caja = document.querySelector("[data-player]");
    if (!caja) return;
    var f = caja.dataset.playerF;
    var calidad = caja.dataset.playerCalidad || "baja";
    if (!f) return;
    var pidiendo = false;
    var intervalo = setInterval(function () {
      if (pidiendo || document.hidden) return;
      pidiendo = true;
      fetch("/api/player?f=" + encodeURIComponent(f) +
            "&calidad=" + encodeURIComponent(calidad), {
        headers: cabeceras(), credentials: "same-origin"
      }).then(function (r) {
        return r.json().catch(function () { return {}; })
          .then(function (datos) { return { ok: r.ok, datos: datos }; });
      }).then(function (x) {
        pidiendo = false;
        if (!x.ok) {
          clearInterval(intervalo);
          location.reload();
          return;
        }
        var d = x.datos || {};
        if (d.estado === "listo" || d.estado === "error") {
          clearInterval(intervalo);
          location.reload();
          return;
        }
        var p = typeof d.progreso === "number" ? d.progreso : 0;
        if (p < 0) p = 0;
        if (p > 100) p = 100;
        var pct = caja.querySelector("[data-player-pct]");
        if (pct) pct.textContent = p + " %";
        var barra = caja.querySelector("[data-player-barra]");
        if (barra) barra.style.setProperty("--p", p.toFixed(1) + "%");
        var texto = caja.querySelector("[data-player-texto]");
        if (texto) texto.textContent = d.estado === "encolado" ? "En cola…" : "Convirtiendo…";
      }).catch(function () { pidiendo = false; });
    }, 500);
  })();

  // ---- «Acerca de»: lo abre el título ----

  (function () {
    var marca = document.querySelector("button.marca");
    var acerca = document.getElementById("dialogo-acerca");
    if (!marca || !acerca) return;
    marca.addEventListener("click", function () { acerca.showModal(); });
  })();

  // ---- el título animado: al pasar el ratón por la tele, al llegar con el
  // teclado y una vez al abrir «Acerca de» ----
  // `titulo.js` dibuja cada instante; aquí solo se le da lienzo y reloj.
  (function () {
    if (!window.TituloAnimado) return;
    // Lo que ocupa la tele, en unidades del dibujo.
    var PARTE_TELE = TituloAnimado.medidas.INICIO_LETRAS;
    var menos = matchMedia("(prefers-reduced-motion: reduce)");
    // Sin ratón encima se da una pasada: entra, se asienta y se va, en 4 s.
    var PASADA = 4 - TituloAnimado.SALE;

    function colores() {
      var css = getComputedStyle(document.documentElement);
      var de = function (n) { return css.getPropertyValue("--titulo-" + n).trim(); };
      return {
        gris: de("gris"), tubo: de("tubo"), carta: de("carta"), vivo: de("vivo"),
        nieve: de("nieve").split(/\s+/),
        piloto: (document.body.dataset.grabando || "0") !== "0"
          ? css.getPropertyValue("--peligro").trim() : ""
      };
    }

    document.querySelectorAll(".marca .titulo, .acerca .titulo").forEach(function (caja) {
      var svg = caja.querySelector("svg");
      var dibujo = {
        letras: new Path2D(svg.querySelector(".letras").getAttribute("d")),
        ancho: svg.viewBox.baseVal.width
      };
      var dentro = false, senal = null, previo = null;

      /** `minimo`: segundos que dura aunque el ratón no esté en la tele. */
      function anima(minimo) {
        var medida = svg.getBoundingClientRect(), densidad = window.devicePixelRatio || 1;
        var lienzo = document.createElement("canvas"), inicio = null, salida = null;
        senal = new TituloAnimado.Senal();
        lienzo.width = Math.round(medida.width * densidad);
        lienzo.height = Math.round(medida.height * densidad);
        lienzo.style.width = medida.width + "px";
        lienzo.style.height = medida.height + "px";
        function cuadro(ahora) {
          if (inicio === null) inicio = ahora;
          var t = (ahora - inicio) / 1000;
          if (salida === null && !dentro && t >= minimo) salida = t;
          var s = salida === null ? null : t - salida;
          // También se quita si la ventana cambia y el dibujo mide otra cosa.
          var cambia = svg.getBoundingClientRect().width !== medida.width;
          if (cambia || (s !== null && s >= TituloAnimado.SALE)) {
            lienzo.remove();
            caja.classList.remove("animado");
            senal = null;
            if (dentro && !cambia) anima(TituloAnimado.SALIDA_MINIMA);     // volvió a entrar durante la salida
            return;
          }
          senal.avanza(t);
          TituloAnimado.dibuja(lienzo, dibujo,
            { t: t, s: s, muestras: senal.muestras() }, colores());
          if (!lienzo.isConnected) { caja.append(lienzo); caja.classList.add("animado"); }
          requestAnimationFrame(cuadro);
        }
        requestAnimationFrame(cuadro);
      }

      caja.addEventListener("pointermove", function (e) {
        var medida = svg.getBoundingClientRect();
        var tele = medida.width * PARTE_TELE / dibujo.ancho;
        var enTele = e.pointerType !== "touch" && e.clientX - medida.left <= tele;
        if (enTele && !dentro && !menos.matches && !senal) anima(TituloAnimado.SALIDA_MINIMA);
        if (enTele && senal) {
          var tramo = dentro && previo
            ? Math.hypot(e.clientX - previo.x, e.clientY - previo.y) / tele : 0;
          senal.mueve((e.clientY - medida.top) / medida.height, tramo);
        }
        previo = { x: e.clientX, y: e.clientY };
        dentro = enTele;
      });
      caja.addEventListener("pointerleave", function () { dentro = false; });

      function pasada() {
        if (!menos.matches && !senal && svg.getBoundingClientRect().width) anima(PASADA);
      }
      var boton = caja.closest("button.marca");
      if (boton) {
        boton.addEventListener("focus", function () {
          if (boton.matches(":focus-visible")) pasada();
        });
        // La ventana tapa la barra y ya no llegará el aviso de que el ratón se va.
        boton.addEventListener("click", function () { dentro = false; });
      }
      var ventana = caja.closest("dialog");
      if (ventana) {
        ventana.addEventListener("toggle", function () { if (ventana.open) pasada(); });
      }
    });
  })();
})();
