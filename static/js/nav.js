/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
// Menu "Jogar" do cabeçalho (templates/base.html, [data-nav-menu]) e sombra do cabeçalho ao rolar.
//
// Abre/fecha pelo atributo data-open no .nav-menu (o CSS em motion.css anima a abertura).
// Fecha ao clicar fora, com Esc, ao escolher um item e quando a página muda.
// Setas ↑/↓ andam pelos itens; Home/End vão ao primeiro/último.
//
// ⚠ Delegação no document: a navegação parcial (site.js) troca o HTML do cabeçalho a cada
//   página, então nenhum listener é preso direto no botão (ele é recriado).
(() => {
  const MENU = '[data-nav-menu]';

  function items(menu) {
    return Array.from(menu.querySelectorAll('.nav-menu__item'));
  }

  function setOpen(menu, open, focusFirst = false) {
    const trigger = menu.querySelector('.nav-menu__trigger');
    if (open) menu.dataset.open = '';
    else delete menu.dataset.open;
    if (trigger) trigger.setAttribute('aria-expanded', String(open));
    if (open && focusFirst) items(menu)[0]?.focus();
  }

  function closeAll(except) {
    document.querySelectorAll(`${MENU}[data-open]`).forEach((menu) => {
      if (menu !== except) setOpen(menu, false);
    });
  }

  document.addEventListener('click', (event) => {
    if (!(event.target instanceof Element)) return;
    const trigger = event.target.closest('.nav-menu__trigger');
    if (trigger) {
      const menu = trigger.closest(MENU);
      closeAll(menu);
      setOpen(menu, !menu.hasAttribute('data-open'));
      return;
    }
    // Clique num item: o site.js faz a navegação; aqui só fecha o menu.
    // Clique fora de qualquer menu: fecha.
    const insideMenu = event.target.closest(MENU);
    if (!insideMenu || event.target.closest('.nav-menu__item')) closeAll();
  });

  document.addEventListener('keydown', (event) => {
    const menu = event.target instanceof Element ? event.target.closest(MENU) : null;
    if (event.key === 'Escape') {
      const open = document.querySelector(`${MENU}[data-open]`);
      if (open) {
        setOpen(open, false);
        open.querySelector('.nav-menu__trigger')?.focus();
      }
      return;
    }
    if (!menu) return;
    const list = items(menu);
    const index = list.indexOf(document.activeElement);
    const onTrigger = event.target.closest('.nav-menu__trigger');
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (onTrigger) setOpen(menu, true, true);
      else list[(index + 1) % list.length]?.focus();
    } else if (event.key === 'ArrowUp' && !onTrigger) {
      event.preventDefault();
      list[(index - 1 + list.length) % list.length]?.focus();
    } else if ((event.key === 'Home' || event.key === 'End') && !onTrigger && index >= 0) {
      event.preventDefault();
      list[event.key === 'Home' ? 0 : list.length - 1]?.focus();
    }
  });

  // Tab para fora do menu (foco foi para outro lugar): fecha.
  document.addEventListener('focusin', (event) => {
    if (!(event.target instanceof Element) || !event.target.closest(MENU)) closeAll();
  });

  // Cabeçalho fixo (motion.css, telas largas): ganha sombra quando a página rolou.
  let ticking = false;
  function updateScrolled() {
    ticking = false;
    document.documentElement.classList.toggle('is-scrolled', window.scrollY > 8);
  }
  window.addEventListener('scroll', () => {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(updateScrolled);
    }
  }, { passive: true });

  document.addEventListener('site:navigated', () => {
    closeAll();
    updateScrolled();
  });
  updateScrolled();
})();
