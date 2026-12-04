/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
// Cabeçalho (templates/base.html): menus [data-nav-menu] ("Jogar" e o de perfil), gaveta do
// hambúrguer no celular, cabeçalho que recolhe ao rolar (sombra, "só a logo", reabrir com
// mouse/teclado/toque), barra de progresso de leitura e contador de moedas animado.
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

  // ---- Gaveta do celular (≤ 800 px): botão [data-nav-burger] abre/fecha os links ----
  // Estado = atributo data-drawer-open no .nav-inner (o CSS do motion.css mostra a gaveta).
  // Como o .nav-inner é recriado a cada página (site.js), a gaveta já volta fechada sozinha.
  function setDrawer(open) {
    const inner = document.querySelector('.site-header .nav-inner');
    const burger = document.querySelector('[data-nav-burger]');
    if (!inner || !burger) return;
    if (open) inner.dataset.drawerOpen = '';
    else delete inner.dataset.drawerOpen;
    burger.setAttribute('aria-expanded', String(open));
    burger.setAttribute('aria-label', open ? 'Fechar menu de navegação' : 'Abrir menu de navegação');
  }

  function drawerOpen() {
    return Boolean(document.querySelector('.site-header .nav-inner[data-drawer-open]'));
  }

  document.addEventListener('click', (event) => {
    if (!(event.target instanceof Element)) return;
    if (event.target.closest('[data-nav-burger]')) {
      closeAll();
      setDrawer(!drawerOpen());
      return;
    }
    // Clique fora do cabeçalho fecha a gaveta
    if (drawerOpen() && !event.target.closest('.site-header')) setDrawer(false);
    const trigger = event.target.closest('.nav-menu__trigger');
    if (trigger) {
      // Menu de perfil (fora da gaveta) abrindo: fecha a gaveta, senão um painel cobre o outro.
      if (!trigger.closest('.nav-links')) setDrawer(false);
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
      } else if (drawerOpen()) {
        setDrawer(false);
        document.querySelector('[data-nav-burger]')?.focus();
      } else if (root.classList.contains('nav-peek')) {
        setPeek(false); // sem menu aberto, Esc recolhe o cabeçalho de novo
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
    if (event.target instanceof Element && !event.target.closest('.site-header') && drawerOpen()) setDrawer(false);
  });

  // ---------------------------------------------------------------------------------------
  // Cabeçalho fixo de vidro (CSS no motion.css, seção "Cabeçalho fixo, de vidro..."):
  //   html.is-scrolled   rolou > 8 px: sombra
  //   html.nav-collapsed rolou mais que a altura do cabeçalho: fica só a logo
  //   html.nav-peek      cabeçalho reaberto por cima do recolhido
  // Como reabrir (peek):
  //   mouse/caneta: passar sobre a logo; fecha 350 ms depois de o ponteiro sair do cabeçalho
  //   teclado: foco (Tab) em qualquer coisa do cabeçalho; fecha quando o foco sai ou com Esc
  //   toque: o 1º toque na logo só abre (não vai para a home); fecha ao tocar fora ou rolar
  // ⚠ Só o foco de TECLADO (:focus-visible) abre. Um toque na logo também dá foco nela antes
  //   do click; se esse foco abrisse, o click seguinte já iria para a home.
  // ⚠ O listener de click é de captura (true) e chama preventDefault: o site.js ignora clicks
  //   com defaultPrevented, então o toque que só abre não dispara a navegação parcial.
  // ---------------------------------------------------------------------------------------
  const root = document.documentElement;
  const HEADER = '.site-header';
  const LEAVE_DELAY = 350;   // ms até recolher depois de o mouse sair
  const TOUCH_SCROLL = 24;   // px rolados depois do toque que recolhem de novo
  let peekSource = null;     // 'pointer' | 'focus' | 'touch' | null
  let peekScrollY = 0;
  let pointerInside = false;
  let leaveTimer = 0;
  let collapseAt = 0;        // px de rolagem a partir dos quais recolhe (altura do cabeçalho + folga)

  function header() {
    return document.querySelector(HEADER);
  }

  function measure() {
    const el = header();
    collapseAt = Math.max(140, (el ? el.offsetHeight : 0) + 40);
  }

  function setPeek(on, source = null) {
    window.clearTimeout(leaveTimer);
    peekSource = on ? source : null;
    peekScrollY = window.scrollY;
    root.classList.toggle('nav-peek', on);
    // Recolhendo: fecha os menus e a gaveta junto (senão ficariam soltos sem o botão)
    if (!on && root.classList.contains('nav-collapsed')) {
      closeAll();
      setDrawer(false);
    }
  }

  function keyboardFocusInHeader() {
    return Boolean(header()?.querySelector(':focus-visible'));
  }

  let ticking = false;
  function updateScrolled() {
    ticking = false;
    const y = window.scrollY;
    root.classList.toggle('is-scrolled', y > 8);
    // Barra de progresso de leitura (.nav-progress no base.html): 0 no topo, 1 no fim.
    // A variável fica no <html> (e não no header) para sobreviver à troca do cabeçalho.
    // has-progress só liga em página que rola de verdade (> meia tela), senão a barra some.
    const max = document.documentElement.scrollHeight - window.innerHeight;
    root.classList.toggle('has-progress', max > window.innerHeight / 2);
    root.style.setProperty('--nav-progress', max > 0 ? Math.min(1, y / max).toFixed(4) : '0');
    const collapsed = y > collapseAt;
    const wasCollapsed = root.classList.contains('nav-collapsed');
    root.classList.toggle('nav-collapsed', collapsed);
    if (!collapsed) {
      if (peekSource) setPeek(false); // voltou ao topo: o cabeçalho já está inteiro
      return;
    }
    if (!wasCollapsed && !peekSource) { // acabou de recolher
      closeAll();
      setDrawer(false);
    }
    // Aberto pelo toque: rolar de novo recolhe. Aberto pelo mouse: recolhe se o ponteiro já
    // saiu (ex.: abriu o menu Jogar e saiu sem clicar) e não há foco de teclado lá dentro.
    if (peekSource === 'touch' && Math.abs(y - peekScrollY) > TOUCH_SCROLL) setPeek(false);
    else if (peekSource === 'pointer' && !pointerInside && !keyboardFocusInHeader()) setPeek(false);
  }
  window.addEventListener('scroll', () => {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(updateScrolled);
    }
  }, { passive: true });
  window.addEventListener('resize', () => {
    measure();
    updateScrolled();
  }, { passive: true });

  // Mouse/caneta. Recolhido, o cabeçalho tem pointer-events: none e só a logo recebe o
  // ponteiro; aberto, o cabeçalho inteiro recebe, então andar da logo até os links mantém aberto.
  document.addEventListener('pointerover', (event) => {
    if (event.pointerType === 'touch' || !(event.target instanceof Element)) return;
    if (!event.target.closest(HEADER)) return;
    pointerInside = true;
    window.clearTimeout(leaveTimer);
    if (root.classList.contains('nav-collapsed') && !root.classList.contains('nav-peek')) {
      setPeek(true, 'pointer');
    }
  });
  document.addEventListener('pointerout', (event) => {
    if (event.pointerType === 'touch' || !(event.target instanceof Element)) return;
    if (!event.target.closest(HEADER)) return;
    const to = event.relatedTarget;
    if (to instanceof Element && to.closest(HEADER)) return; // só andou dentro do cabeçalho
    pointerInside = false;
    if (peekSource !== 'pointer') return;
    window.clearTimeout(leaveTimer);
    leaveTimer = window.setTimeout(() => {
      // Menu Jogar aberto ou foco de teclado lá dentro: espera (o click fora/scroll recolhe)
      if (pointerInside || keyboardFocusInHeader() || document.querySelector(`${MENU}[data-open]`) || drawerOpen()) return;
      setPeek(false);
    }, LEAVE_DELAY);
  });

  // Toque: 1º toque na logo recolhida só abre. Toque/click fora do cabeçalho aberto recolhe.
  document.addEventListener('click', (event) => {
    if (!(event.target instanceof Element)) return;
    const collapsed = root.classList.contains('nav-collapsed');
    if (!collapsed) return;
    if (!root.classList.contains('nav-peek') && event.target.closest(`${HEADER} .brand`)) {
      event.preventDefault();
      setPeek(true, 'touch');
      return;
    }
    if (root.classList.contains('nav-peek') && !event.target.closest(HEADER)) setPeek(false);
  }, true);

  // Teclado: Tab chegando no cabeçalho abre; saindo dele recolhe.
  document.addEventListener('focusin', (event) => {
    if (!(event.target instanceof Element) || !root.classList.contains('nav-collapsed')) return;
    const inHeader = event.target.closest(HEADER);
    if (inHeader && event.target.matches(':focus-visible') && !root.classList.contains('nav-peek')) {
      setPeek(true, 'focus');
    } else if (!inHeader && peekSource === 'focus') {
      setPeek(false);
    }
  });

  // ---------------------------------------------------------------------------------------
  // Contador de moedas (.nav-coins__value[data-coins] no base.html)
  // O servidor manda o saldo atual a cada página. O último saldo mostrado fica no sessionStorage;
  // se mudou (ganhou numa batalha, gastou na loja...), o número corre do antigo até o novo e o
  // chip pisca verde (ganho) ou vermelho (gasto) com um "+N"/"-N" subindo (CSS no motion.css).
  // ⚠ Menos movimento no sistema: troca direto, sem contar nem flutuar.
  // ⚠ A 1ª página da aba não anima (não há valor anterior guardado).
  // ---------------------------------------------------------------------------------------
  const COINS_KEY = 'pokemon-battle-last-coins';
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let coinsFrame = 0;

  function animateCoins() {
    const el = document.querySelector('.nav-coins__value[data-coins]');
    if (!el) return;
    const target = Number.parseInt(el.dataset.coins, 10);
    if (!Number.isFinite(target)) return;
    let previous = null;
    try {
      previous = sessionStorage.getItem(COINS_KEY);
      sessionStorage.setItem(COINS_KEY, String(target));
    } catch {}
    const from = previous === null ? target : Number.parseInt(previous, 10);
    if (!Number.isFinite(from) || from === target || reduceMotion.matches) return;

    const chip = el.closest('.nav-coins');
    const diff = target - from;
    chip.classList.remove('is-gain', 'is-loss');
    void chip.offsetWidth; // reinicia a animação do CSS se ela já tinha rodado
    chip.classList.add(diff > 0 ? 'is-gain' : 'is-loss');
    const float = document.createElement('span');
    float.className = 'nav-coins__delta';
    float.setAttribute('aria-hidden', 'true');
    float.textContent = (diff > 0 ? '+' : '') + diff;
    chip.append(float);
    float.addEventListener('animationend', () => float.remove());

    window.cancelAnimationFrame(coinsFrame);
    const duration = Math.min(1200, 400 + Math.abs(diff) * 4);
    const start = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - t) ** 3;
      el.textContent = String(Math.round(from + diff * eased));
      if (t < 1) coinsFrame = window.requestAnimationFrame(step);
      else el.textContent = String(target);
    };
    el.textContent = String(from);
    coinsFrame = window.requestAnimationFrame(step);
  }

  document.addEventListener('site:navigated', () => {
    closeAll();
    animateCoins();
    // Página nova: começa recolhida de novo (se ainda estiver rolada) e remede a altura,
    // que muda conforme os itens do cabeçalho (logado ou não, isca ativa, etc.).
    pointerInside = false;
    setPeek(false);
    measure();
    updateScrolled();
  });
  measure();
  updateScrolled();
  animateCoins();
})();
