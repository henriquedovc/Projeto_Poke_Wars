// ⚠ Mudou este arquivo? Troque o ?v= dele em templates/home.html e o asset_v em templates/base.html (cache).
// ⚠ Só roda quando a home é aberta direto (F5/URL); pela navegação parcial do site.js o texto aparece inteiro, sem animação.
// Tela de início: "digita" o texto da caixa de diálogo letra por letra.
// O texto completo continua no HTML (sem JS ele aparece inteiro). Cada letra vira
// um <span> escondido com visibility, então a quebra de linha já é a final e nada
// fica cortado, em qualquer largura de tela.
(function () {
  const box = document.querySelector('[data-typewriter]');
  if (!box) return;
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const CHAR_MS = 45;
  const LINE_PAUSE_MS = 450;
  const chars = [];

  box.querySelectorAll('.dialog-box__line').forEach((line, index) => {
    const text = line.textContent.trim();
    // leitor de tela lê a frase inteira; as letras animadas ficam ocultas para ele
    const readable = document.createElement('span');
    readable.className = 'visually-hidden';
    readable.textContent = text;
    const animated = document.createElement('span');
    animated.setAttribute('aria-hidden', 'true');
    for (const ch of text) {
      const span = document.createElement('span');
      span.className = 'dialog-box__char--hidden';
      span.textContent = ch;
      animated.appendChild(span);
      chars.push({ span, pauseBefore: index > 0 && span === animated.firstChild });
    }
    line.replaceChildren(readable, animated);
  });

  box.classList.add('is-typing');
  let i = 0;
  function typeNext() {
    if (i >= chars.length) {
      box.classList.remove('is-typing');
      return;
    }
    chars[i].span.classList.remove('dialog-box__char--hidden');
    i += 1;
    const next = chars[i];
    setTimeout(typeNext, next && next.pauseBefore ? LINE_PAUSE_MS : CHAR_MS);
  }
  setTimeout(typeNext, 200);
})();
