/* El tema de la página: día (el de siempre) o noche.

   Va aparte de `app.js` y sin `defer`, en la cabecera: tiene que poner el tema
   antes de que se pinte nada, o cada página daría un fogonazo blanco de noche.
   La elección se guarda en este navegador; cada aparato tiene la suya. */

(function () {
  "use strict";

  var CLAVE = "tema";
  var COLOR_BARRA = { dia: "#ffffff", noche: "#151517" };
  var raiz = document.documentElement;

  // Con el almacenamiento bloqueado por el navegador, leer o escribir lanza un
  // error: el botón sigue valiendo, pero la elección dura lo que la página.
  function guardado() {
    try { return localStorage.getItem(CLAVE); } catch (e) { return null; }
  }
  function guarda(tema) {
    try { localStorage.setItem(CLAVE, tema); }
    catch (e) { console.warn("No se pudo recordar el tema:", e); }
  }

  // También antes de pintar: lo que solo vale con JavaScript, o solo sin él,
  // ocupa su sitio desde el principio y no empuja a nadie al aparecer.
  raiz.classList.add("con-js");

  function pon(tema) {
    var noche = tema === "noche";
    raiz.dataset.tema = noche ? "noche" : "dia";
    document.querySelector('meta[name="theme-color"]').content = COLOR_BARRA[raiz.dataset.tema];
    var boton = document.querySelector("[data-tema-boton]");
    if (!boton) return;
    boton.title = noche ? "Cambiar a modo día" : "Cambiar a modo noche";
    boton.setAttribute("aria-label", boton.title);
  }

  pon(guardado());

  document.addEventListener("DOMContentLoaded", function () {
    pon(raiz.dataset.tema);
    var boton = document.querySelector("[data-tema-boton]");
    if (!boton) return;
    boton.addEventListener("click", function () {
      var nuevo = raiz.dataset.tema === "noche" ? "dia" : "noche";
      pon(nuevo);
      guarda(nuevo);
    });
  });

  // Otra pestaña abierta cambia a la vez.
  window.addEventListener("storage", function (ev) {
    if (ev.key === CLAVE) pon(ev.newValue);
  });
})();
