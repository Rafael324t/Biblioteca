// app/static/carrusel.js
// Flechas de los carruseles de portadas: mueven la fila casi una pantalla hacia el lado
// elegido y se ocultan cuando ya no hay más portadas en esa dirección.
document.querySelectorAll('.carrusel').forEach(function (c) {
  var fila = c.querySelector('.fila-portadas'), izq = c.querySelector('.izq'), der = c.querySelector('.der');
  function actualizar() {
    izq.hidden = fila.scrollLeft < 10;
    der.hidden = fila.scrollLeft + fila.clientWidth >= fila.scrollWidth - 10;
  }
  izq.addEventListener('click', function () { fila.scrollBy({ left: -fila.clientWidth * 0.85, behavior: 'smooth' }); });
  der.addEventListener('click', function () { fila.scrollBy({ left: fila.clientWidth * 0.85, behavior: 'smooth' }); });
  fila.addEventListener('scroll', actualizar);
  window.addEventListener('resize', actualizar);
  actualizar();
});
