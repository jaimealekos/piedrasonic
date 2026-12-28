/* La animación del título: dibuja un momento cualquiera de sus tres partes.

   Entrada: la carta de ajuste se cierra en un punto, como un tubo al apagarse;
   el punto es una piedra que sube, cae y golpea la pantalla; sus ondas vuelven
   a dibujar la carta, salen por el altavoz y llenan el nombre de nieve de canal
   sin emisión. Las letras no se mueven.
   Latido: mientras el ratón sigue en la tele, la nieve no para. Una señal la
   cruza desde el altavoz copiando lo que hace el ratón, como un osciloscopio, y
   la pantalla late con una gota cada poco.
   Salida: la nieve se aplasta en una raya, la raya vuelve al altavoz y las
   ondas se cierran en el centro de la pantalla.

   El original está en `herramientas/titulo.js` del espacio de coordinación; las
   apps llevan copia, que escribe `componer_titulo.py`. En la web se dibuja en
   vivo; en Windows, `make_titulo.py` saca de aquí los fotogramas de la tele y
   las medidas, y `titulo_animado.py` hace la nieve. */
(function () {
'use strict';

const GOLPE = .86;                  // s: la piedra toca la pantalla
const SALIDA = .30;                 // s: del golpe a la primera letra
const VELOCIDAD = 7000;             // unidades del dibujo por segundo
const ENTRADA = 2.9;                // s: todo asentado, empieza el latido
const LATIDO = 2;                   // s entre gota y gota
const SALE = 1.2;                   // s que dura la salida
const APLASTA = .34;                // s: la nieve ya es una raya
const RECOGE = .78;                 // s: la raya ha vuelto al altavoz
const DESHILACHADO = 700;           // lo que tarda en cerrarse por el borde
const NIEVE_POR_SEGUNDO = 25;       // cuadros de nieve, como la tele de entonces
const RETARDO = .9;                 // s que tarda la señal en cruzar el nombre
const MUESTRAS = 48;                // puntos de la señal a lo largo del nombre
const EJE = .63;                    // altura de la raya: media letra baja
const GRANO = 13;                   // alto del grano, en unidades del dibujo
const ALTO = 754, ARRIBA = 739;     // el dibujo va de -739 a 15
const TELE = { ancho: 330, alto: 228 };
const K = ALTO / TELE.alto;
const INICIO_LETRAS = TELE.ancho * K;
const CX = 122, CY = 106;           // centro del tubo

const fija = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const suave = (a, b, v) => { v = fija((v - a) / (b - a)); return v * v * (3 - 2 * v); };
const canales = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
const mezcla = (a, b, t) => {
  a = canales(a); b = canales(b);
  return `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * fija(t)))})`;
};

const D_TUBO = 'M58 26Q122 21 186 26Q220 26 220 60Q225 106 220 152Q220 186 186 186Q122 191 58 186Q24 186 24 152Q19 106 24 60Q24 26 58 26z';
const TUBO = new Path2D(D_TUBO);
const CUERPO = new Path2D('M16 0h298a16 16 0 0 1 16 16v180a16 16 0 0 1 -16 16h-298a16 16 0 0 1 -16 -16v-180a16 16 0 0 1 16 -16z' + D_TUBO);
const PATAS = new Path2D('M36 210h44v18h-44zM250 210h44v18h-44z');
const RANURAS = [26, 52, 78, 112, 134].map(y => {
  const d = new Path2D(); d.roundRect(252, y, 54, 12, 2); return d;
});
const BOTON = new Path2D(); BOTON.arc(293, 173, 13, 0, 7);

/* ---- la pantalla ---- */

const ANILLOS = [[0, 1], [.17, .62], [.36, .34]];      // [retraso, fuerza]
const radio = tau => tau <= 0 ? 0 : 300 * tau + 60 * tau * tau;

/** Las ondas vivas: radio, empuje sobre la carta y fuerza del trazo. */
function ondasDe(t, s) {
  const vivas = [];
  const nace = (tau, fuerza) => {
    if (tau <= 0) return;
    const r = radio(tau);
    vivas.push({ r, empuje: fuerza * 11 * Math.exp(-1.1 * tau) * suave(0, .08, tau),
      fuerza: r > 150 ? 0 : fuerza * (1 - r / 165) });
  };
  for (const [retraso, fuerza] of ANILLOS) nace(t - GOLPE - retraso, fuerza);
  const gota = latido(t, s);
  if (gota !== null) { nace(gota, .5); nace(gota - .16, .26); }
  if (s !== null) {
    const u = (s - RECOGE + .1) / (SALE - RECOGE);    // vuelven al centro
    if (u > 0 && u < 1) {
      vivas.push({ r: 150 * (1 - u) ** 1.4, empuje: -9 * Math.sin(Math.PI * u),
        fuerza: .9 * Math.sin(Math.PI * u) });
    }
  }
  return vivas;
}

/** Segundos desde la última gota, o null. Al salir no caen más. */
function latido(t, s) {
  if (t < ENTRADA) return null;
  const u = (t - ENTRADA) % LATIDO;
  return s !== null && u < s ? null : u;
}

/** Lo que las ondas apartan un punto de la carta. */
function ondula(x, y, vivas) {
  const dx = x - CX, dy = y - CY, d = Math.hypot(dx, dy) || 1;
  let e = 0;
  for (const { r, empuje } of vivas) {
    const q = (d - r) / 17;
    e += empuje * Math.exp(-q * q);
  }
  return [x + dx / d * e, y + dy / d * e];
}

/** La carta de ajuste: los mismos trazos que `marca.svg`, ondulados. */
function carta(g, vivas, tono) {
  const camino = puntos => {
    g.beginPath();
    puntos.forEach((p, i) => {
      const q = ondula(...p, vivas);
      if (i) g.lineTo(...q); else g.moveTo(...q);
    });
  };
  const recta = (x1, y1, x2, y2) => Array.from({ length: 25 },
    (_, i) => [x1 + (x2 - x1) * i / 24, y1 + (y2 - y1) * i / 24]);
  const linea = (puntos, ancho, opacidad) => {
    camino(puntos); g.lineWidth = ancho; g.globalAlpha = opacidad; g.stroke();
  };
  const caja = (x, y, w, h, opacidad) => {
    camino([...recta(x, y, x + w, y), ...recta(x + w, y, x + w, y + h),
      ...recta(x + w, y + h, x, y + h), ...recta(x, y + h, x, y)]);
    g.globalAlpha = opacidad; g.fill();
  };
  const disco = Array.from({ length: 73 },
    (_, i) => [CX + 66 * Math.cos(i * Math.PI / 36), CY + 66 * Math.sin(i * Math.PI / 36)]);

  g.fillStyle = g.strokeStyle = tono;
  for (let x = 38; x < 230; x += 28) linea(recta(x, 14, x, 198), 2, .38);
  for (let y = 22; y < 200; y += 28) linea(recta(14, y, 230, y), 2, .38);
  g.save();
  camino(disco); g.clip();
  g.globalCompositeOperation = 'destination-out'; caja(50, 34, 144, 144, 1);
  g.globalCompositeOperation = 'source-over';
  caja(56, 40, 132, 18, .5);
  [.95, .78, .6, .44, .3, .16].forEach((a, i) => caja(56 + i * 22, 58, 22, 34, a));
  caja(56, 92, 132, 5, 1);
  [.12, .28, .46, .64, .82, 1].forEach((a, i) => caja(56 + i * 22, 102, 22, 24, a));
  for (let i = 0; i < 11; i++) caja(60 + i * 12, 131, 6, 22, .85);
  caja(56, 157, 132, 16, .4);
  g.restore();
  linea(disco, 4.5, 1);
  g.globalAlpha = 1;
}

/** El tubo se cierra en una raya y la raya en un punto. */
function apagado(g, t, vivo) {
  const encoge = fija((t - .26) / .14), a = suave(.08, .26, t);
  g.globalAlpha = a;
  g.fillStyle = mezcla(vivo, '#ffffff', .75 * a);
  g.beginPath();
  g.ellipse(CX, CY, Math.max(6.5, 100 * (1 - encoge ** 2.2)), 3 + 3.5 * encoge, 0, 0, 7);
  g.fill();
}

/** La piedra toma impulso, sube y cae, con su estela y su reflejo. */
function piedra(g, t, vivo) {
  const q = (t - .4) / (GOLPE - .4);
  const impulso = suave(0, .16, q) * (1 - suave(.16, .3, q)), vuelo = fija((q - .16) / .84);
  const estira = 1 + .5 * Math.abs(1 - 2 * vuelo) * (q > .16) - .3 * impulso;
  const brillo = g.shadowBlur;
  for (let i = 5; i >= 0; i--) {
    const s = fija(vuelo - i * .028);
    g.globalAlpha = i ? .2 * (1 - i / 6) : 1;
    g.shadowBlur = i ? 0 : brillo;
    g.fillStyle = i ? vivo : mezcla(vivo, '#ffffff', .8);
    g.beginPath();
    g.ellipse(CX, CY + 5 * impulso - 232 * s * (1 - s),
      6.5 / Math.sqrt(estira), 6.5 * estira, 0, 0, 7);
    g.fill();
  }
  const r = 15 - 9 * vuelo;
  g.globalAlpha = .5 * vuelo ** 3; g.shadowBlur = 0;
  g.strokeStyle = vivo; g.lineWidth = 2;
  g.beginPath(); g.ellipse(CX, CY, r, r * .4, 0, 0, 7); g.stroke();
}

function ondas(g, vivas, destello, vivo) {
  for (const { r, fuerza } of vivas) {
    if (fuerza < .01) continue;
    g.globalAlpha = fuerza;
    g.strokeStyle = mezcla(vivo, '#ffffff', .6 * (1 - r / 150));
    g.lineWidth = 6 - 3.4 * r / 150;
    g.beginPath(); g.arc(CX, CY, r, 0, 7); g.stroke();
  }
  g.shadowBlur = 0;
  g.globalAlpha = destello;
  g.fillStyle = mezcla(vivo, '#ffffff', .5);
  g.fillRect(0, 0, 240, 210);
}

function pantalla(g, t, s, color, escala) {
  const tau = t - GOLPE, vivas = ondasDe(t, s);
  g.save(); g.clip(TUBO);
  g.fillStyle = color.tubo; g.fillRect(0, 0, 240, 210);
  if (t < .26 || tau >= 0) {
    // En lienzo propio: el disco de la carta borra la reja, no la tele.
    const capa = document.createElement('canvas');
    capa.width = Math.ceil(240 * escala); capa.height = Math.ceil(210 * escala);
    const p = capa.getContext('2d');
    p.scale(escala, escala);
    if (t < .26) {
      const alto = 1 - .985 * fija(t / .26) ** 3;
      p.translate(0, CY * (1 - alto)); p.scale(1, alto);
    } else if (radio(tau) < 150) {
      p.beginPath(); p.arc(CX, CY, radio(tau), 0, 7); p.clip();
    }
    carta(p, vivas, color.carta);
    g.drawImage(capa, 0, 0, capa.width / escala, capa.height / escala);
  }
  g.shadowColor = color.vivo; g.shadowBlur = 20 * escala;
  if (t > .08 && t < .4) apagado(g, t, color.vivo);
  else if (t >= .4 && tau < 0) piedra(g, t, color.vivo);
  else if (tau >= 0) {
    const fin = s === null ? 0 : Math.exp(-(((s - SALE + .16) / .07) ** 2));
    ondas(g, vivas, .55 * Math.exp(-9 * tau) + .3 * fin, color.vivo);
  }
  g.restore();
}

/* ---- la caja ---- */

/** El altavoz se enciende al pasar la onda, de la pantalla hacia fuera; en la
    salida, al tragarse la raya, de fuera hacia la pantalla. */
function encendido(t, s, orden) {
  const golpe = u => suave(-.05, .04, u) * Math.exp(-2.7 * Math.max(0, u));
  const retraso = SALIDA * .55 + orden * .03, gota = latido(t, s);
  let luz = golpe(t - GOLPE - retraso);
  luz += .2 * suave(GOLPE + SALIDA, ENTRADA, t);          // suena mientras hay nieve
  if (gota !== null) luz += .55 * golpe(gota - retraso) * (1 - suave(1.5, LATIDO, gota));
  if (s !== null) {
    luz *= 1 - suave(0, APLASTA, s);
    const u = s - RECOGE + .1 - (2 - orden) * .03;
    luz += suave(-.12, .04, u) * (1 - suave(.06, .3, u));
  }
  return fija(luz);
}

function tele(g, t, s, color, escala) {
  const tau = t - GOLPE;
  // Acusa el golpe: se aplasta sobre sus patas, sin salirse del dibujo.
  const golpe = tau > 0 ? Math.max(0, Math.exp(-7 * tau) * Math.sin(tau * 26)) : 0;
  g.save();
  g.translate(0, -ARRIBA); g.scale(K, K);
  g.translate(0, TELE.alto * .04 * golpe); g.scale(1, 1 - .04 * golpe);
  pantalla(g, t, s, color, escala);
  g.fillStyle = color.gris;
  const caja = new Path2D(CUERPO);
  RANURAS.forEach(r => caja.addPath(r));
  caja.addPath(BOTON);
  g.fill(caja, 'evenodd'); g.fill(PATAS);
  if (color.piloto) { g.fillStyle = color.piloto; g.fill(BOTON); }
  g.shadowColor = color.vivo;
  RANURAS.forEach((ranura, i) => {
    const luz = encendido(t, s, Math.abs(i - 2));
    if (luz < .01) return;
    g.globalAlpha = luz; g.shadowBlur = 14 * escala;
    g.fillStyle = mezcla(color.vivo, '#ffffff', .6 * luz);
    g.fill(ranura);
  });
  g.restore();
}

/* ---- la nieve ---- */

/** Azar repetible: la nieve de un cuadro es siempre la misma. */
function azar(semilla) {
  let s = Math.imul(semilla + 1, 0x9E3779B1);
  return () => {
    s = s + 0x6D2B79F5 | 0;
    let r = Math.imul(s ^ s >>> 15, 1 | s);
    r = r + Math.imul(r ^ r >>> 7, 61 | r) ^ r;
    return ((r ^ r >>> 14) >>> 0) / 4294967296;
  };
}

/** Lo que el ratón ha ido haciendo en la tele, para llevarlo a la nieve. */
class Senal {
  constructor() {
    this.altura = this.meta = .5;     // 0 arriba, 1 abajo
    this.energia = 0;                 // 0 quieto, 1 agitado
    this.rastro = [];                 // [t, altura, energia], lo último delante
  }
  /** El ratón está a `altura` y se ha movido `tramo` (1 = el ancho de la tele). */
  mueve(altura, tramo) {
    this.meta = fija(altura);
    this.energia = fija(this.energia + tramo * 1.5);
  }
  avanza(t) {
    const dt = this.rastro.length ? t - this.rastro[0][0] : 0;
    this.altura += (this.meta - this.altura) * (1 - Math.exp(-dt / .07));
    this.energia *= Math.exp(-dt / .45);
    this.rastro.unshift([t, this.altura, this.energia]);
    while (this.rastro.length > 2 && this.rastro.at(-2)[0] < t - RETARDO) this.rastro.pop();
  }
  /** [altura, energia] en cada punto del nombre: lejos llega lo de antes. */
  muestras() {
    let k = 0;
    return Array.from({ length: MUESTRAS }, (_, i) => {
      const t = this.rastro[0][0] - RETARDO * i / (MUESTRAS - 1);
      while (k < this.rastro.length - 1 && this.rastro[k][0] > t) k++;
      return this.rastro[k].slice(1);
    });
  }
}

/** Luz de la señal, de 0 a 1, a lo largo (`x`) y a lo alto (`y`) del nombre. */
function luzDe(muestras, t) {
  const curva = muestras.map(([altura, energia], i) => {
    const x = i / (MUESTRAS - 1);
    return {
      centro: .14 + .72 * altura + .09 * Math.sin(6.283 * (1.5 * x - .7 * t)) +
        .17 * energia * Math.sin(6.283 * (6 * x - 4 * t)),
      ancho: .12 + .07 * energia, fuerza: .6 + .4 * energia
    };
  });
  return (x, y) => {
    const { centro, ancho, fuerza } = curva[Math.round(fija(x) * (MUESTRAS - 1))];
    return fuerza * Math.exp(-(((y - centro) / ancho) ** 2));
  };
}

/** Qué parte del nombre tiene nieve: hasta dónde llega, el alto de la franja
    alrededor de su eje (1 = todo) y lo que brilla de más. */
function franja(t, s, ancho) {
  const llega = INICIO_LETRAS + (t - (s || 0) - GOLPE - SALIDA) * VELOCIDAD;
  const lleno = Math.min(llega, ancho + DESHILACHADO);
  if (s === null) return { hasta: lleno, alto: 1, brillo: 0 };
  const recoge = fija((s - APLASTA * .8) / (RECOGE - APLASTA * .8)) ** 2;
  return {
    hasta: INICIO_LETRAS + (Math.min(lleno, ancho + DESHILACHADO) - INICIO_LETRAS) * (1 - recoge),
    alto: 1 - .92 * suave(0, APLASTA, s), brillo: suave(.08, APLASTA, s)
  };
}

function nieve(g, t, s, titulo, muestras, color, unidad) {
  const { hasta, alto: abre, brillo } = franja(t, s, titulo.ancho);
  const fin = Math.min(titulo.ancho, hasta);
  if (fin <= INICIO_LETRAS || (s !== null && s >= RECOGE)) return;
  // El grano no baja de un píxel: más fino se promedia y queda gris.
  const alto = Math.max(GRANO, 1 / unidad), largo = alto * 1.3;
  const columnas = Math.ceil((fin - INICIO_LETRAS) / largo), filas = Math.ceil(ALTO / alto);
  const capa = document.createElement('canvas');
  capa.width = columnas; capa.height = filas;
  const p = capa.getContext('2d'), datos = p.createImageData(columnas, filas);
  const tonos = color.nieve.map(canales), dado = azar(Math.floor(t * NIEVE_POR_SEGUNDO));
  const luz = luzDe(muestras, t), largoNombre = titulo.ancho - INICIO_LETRAS;
  const borde = s === null ? DESHILACHADO : DESHILACHADO * .35;
  const cae = Array.from({ length: columnas },
    (_, c) => suave(0, borde, hasta - INICIO_LETRAS - c * largo));
  for (let f = 0, i = 0; f < filas; f++) {
    const y = (f + .5) / filas;
    // Al aplastarse se deshace por arriba y por abajo, no se recorta.
    const lejos = Math.abs(y - EJE) / (abre * .56);
    const fila = abre === 1 ? 1 : 1 - suave(.75, 1.1, lejos);
    let grano = 0;
    for (let c = 0; c < columnas; c++, i += 4) {
      // El haz arrastra: a veces el grano sigue siendo el de al lado.
      if (dado() > .35) grano = dado();
      const v = grano * .72 + .62 * Math.max(brillo, luz(c * largo / largoNombre, y));
      datos.data.set(tonos[Math.min(tonos.length - 1, Math.floor(v * tonos.length))], i);
      datos.data[i + 3] = dado() < cae[c] * fila ? 255 : 0;
    }
  }
  p.putImageData(datos, 0, 0);
  g.save();
  g.clip(titulo.letras);
  g.imageSmoothingEnabled = false;
  g.drawImage(capa, INICIO_LETRAS, -ARRIBA, columnas * largo, filas * alto);
  g.restore();
}

/* ---- lo que se usa fuera ---- */

/** Pinta un momento ocupando todo el lienzo.
    titulo: { letras: Path2D, ancho }, en unidades del dibujo.
    momento: { t, s, muestras }: segundos desde que entró el ratón, segundos
    desde que empezó la salida (o null) y lo que da `Senal.muestras()`; sin
    muestras no se pinta el nombre, solo la tele.
    color: { gris, tubo, carta, vivo, nieve: [tonos], piloto }, en #rrggbb;
    `piloto` es opcional: el botón encendido. */
function dibuja(lienzo, titulo, { t, s = null, muestras }, color) {
  const g = lienzo.getContext('2d'), unidad = lienzo.width / titulo.ancho;
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.clearRect(0, 0, lienzo.width, lienzo.height);
  g.setTransform(unidad, 0, 0, lienzo.height / ALTO, 0, ARRIBA * lienzo.height / ALTO);
  if (muestras) {
    g.fillStyle = color.gris; g.fill(titulo.letras);
    nieve(g, t, s, titulo, muestras, color, unidad);
  }
  tele(g, t, s, color, unidad * K);
}

/** La salida no empieza antes de que haya algo de nieve que recoger. */
const SALIDA_MINIMA = GOLPE + SALIDA + .25;

window.TituloAnimado = { dibuja, Senal, SALE, SALIDA_MINIMA,
  // Lo que necesita quien haga la nieve por su cuenta (Windows).
  medidas: { GOLPE, SALIDA, VELOCIDAD, ENTRADA, LATIDO, SALE, APLASTA, RECOGE,
    DESHILACHADO, NIEVE_POR_SEGUNDO, RETARDO, MUESTRAS, EJE, GRANO, ALTO,
    INICIO_LETRAS, SALIDA_MINIMA } };
})();
