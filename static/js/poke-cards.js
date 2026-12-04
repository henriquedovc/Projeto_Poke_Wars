/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
// Cartas colecionáveis (Pokédex / Meus Pokémon) e abas da ficha do Pokémon.
//
// - Carta (.tcg-card): inclina em 3D seguindo o mouse e move o brilho holográfico (--gx).
//   Só com mouse/caneta e sem "reduzir movimento"; no toque não faz nada.
// - Abas (.pokemon-tabs): mostram um .pokemon-tabpanel e escondem os outros (atributo hidden).
//   Setas ←/→, Home e End trocam de aba (padrão de acessibilidade de tablist).
//
// ⚠ Delegação no document: a navegação parcial (site.js) troca o HTML do <main> a cada página,
//   então nenhum listener é preso direto nas cartas ou nas abas.
(() => {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // ---------- inclinação 3D (suave) ----------
  // Inclinação máxima em graus. Era 8°/7° com a perspectiva na grade inteira, o que distorcia
  // demais as cartas longe do centro da grade (pedido do usuário: bem mais discreto).
  const MAX_TILT = 4;
  // ⚠ A caixa da carta é medida UMA vez, sem inclinação, quando o mouse entra. Medir a cada
  //   movimento (getBoundingClientRect) mede a carta já inclinada: a caixa encolhe, a conta
  //   passa de 0..1, a carta inclina mais e entra num ciclo que a deixava quase de lado.
  const boxes = new WeakMap();

  document.addEventListener('pointermove', (event) => {
    if (event.pointerType === 'touch' || reduceMotion.matches) return;
    const card = event.target.closest && event.target.closest('.tcg-card');
    if (!card) return;
    let box = boxes.get(card);
    if (!box) {
      card.style.transform = '';
      box = card.getBoundingClientRect();
      boxes.set(card, box);
    }
    const clamp = (v) => Math.min(1, Math.max(0, v));
    const x = clamp((event.clientX - box.left) / box.width);    // 0 = esquerda, 1 = direita
    const y = clamp((event.clientY - box.top) / box.height);    // 0 = topo, 1 = base
    // perspective() no próprio transform: cada carta tem o seu ponto de fuga (no centro dela)
    card.style.transform = `perspective(700px) rotateY(${((x - 0.5) * 2 * MAX_TILT).toFixed(2)}deg) rotateX(${((0.5 - y) * 2 * MAX_TILT).toFixed(2)}deg) translateY(-3px)`;
    card.style.setProperty('--gx', `${Math.round(x * 100)}%`);
  });

  // pointerout sobe (bubbles), então serve de "saiu da carta" com delegação
  document.addEventListener('pointerout', (event) => {
    const card = event.target.closest && event.target.closest('.tcg-card');
    if (!card || card.contains(event.relatedTarget)) return;
    card.style.transform = '';
    boxes.delete(card);
  });

  // rolar a página muda a posição da carta na tela: mede de novo no próximo movimento
  window.addEventListener('scroll', () => {
    document.querySelectorAll('.tcg-card').forEach((card) => boxes.delete(card));
  }, { passive: true });

  // ---------- abas da ficha ----------
  function selectTab(tab, focus) {
    const list = tab.closest('.pokemon-tabs');
    list.querySelectorAll('[data-tab]').forEach((other) => {
      const on = other === tab;
      other.classList.toggle('is-on', on);
      other.setAttribute('aria-selected', on ? 'true' : 'false');
      other.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(other.dataset.tab);
      if (panel) panel.hidden = !on;
    });
    if (focus) tab.focus();
  }

  document.addEventListener('click', (event) => {
    const tab = event.target.closest && event.target.closest('.pokemon-tabs [data-tab]');
    if (tab) selectTab(tab, false);
  });

  document.addEventListener('keydown', (event) => {
    const tab = event.target.closest && event.target.closest('.pokemon-tabs [data-tab]');
    if (!tab) return;
    const tabs = Array.from(tab.closest('.pokemon-tabs').querySelectorAll('[data-tab]'));
    const index = tabs.indexOf(tab);
    const next = {
      ArrowRight: tabs[(index + 1) % tabs.length],
      ArrowLeft: tabs[(index - 1 + tabs.length) % tabs.length],
      Home: tabs[0],
      End: tabs[tabs.length - 1],
    }[event.key];
    if (!next) return;
    event.preventDefault();
    selectTab(next, true);
  });
})();
