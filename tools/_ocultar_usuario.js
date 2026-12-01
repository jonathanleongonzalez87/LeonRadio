// Pantallazos: oculta el nombre de usuario de Windows de las rutas visibles (unidad, carpeta Users y usuario).
// Sin barras invertidas escritas a mano: Playwright incrusta este texto y una barra seguida de U rompe el script.
(() => {
  const BS = String.fromCharCode(92);
  const marca = "C:" + BS + "Users" + BS;
  const re = new RegExp("C:" + BS + BS + "Users" + BS + BS + "[^" + BS + BS + BS + "s]+", "g");
  const fix = (n) => { if (n.nodeType !== 3 || !n.nodeValue.includes(marca)) return; const nuevo = n.nodeValue.replace(re, marca + "usuario"); if (nuevo !== n.nodeValue) n.nodeValue = nuevo; };   // solo si cambia: si no, el observador se llamaría a sí mismo sin fin
  const walk = (root) => { const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode())) fix(n); };
  window.__ocultar = () => walk(document.body);          // se llama justo antes de cada captura
  const arrancar = () => {
    walk(document.body);
    new MutationObserver((ms) => ms.forEach((m) => { m.addedNodes.forEach((a) => (a.nodeType === 3 ? fix(a) : walk(a))); if (m.type === "characterData") fix(m.target); }))
      .observe(document.body, { childList: true, subtree: true, characterData: true });
  };
  if (document.body) arrancar(); else document.addEventListener("DOMContentLoaded", arrancar);
})();
