/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
/*
 * Cutscene da auto-batalha: 10 segundos por encontro, genérica (sem os pokémon de verdade).
 *
 * Como funciona:
 * - A view manda um <script id="auto-cutscene-data"> (battles/templates/battles/_auto_cutscene.html)
 *   com a lista de encontros [{outcome, label}] só na primeira vez depois do POST
 *   (resumo da rodada e botão AUTO da tela de batalha). Sem esse JSON, nada acontece.
 * - Cada encontro dura ENCOUNTER_MS (10 s): faixa "Batalhando..." enchendo, um palco que
 *   se alterna entre 3 cenas (silhuetas no campo, pokébola girando, mini mapa) e a caixa de
 *   texto estilo GBA escrevendo frases genéricas com impacto e som. Nos últimos ~2 s aparece
 *   o resultado daquele encontro (Vitória / Derrota / Captura / Fugiu).
 * - Sem botão de pular (pedido: durar 10 s). Enquanto toca, o resto da página fica inert.
 *
 * ⚠ Só visual: o resultado já foi decidido e salvo no servidor antes. Este arquivo só lê
 *   o JSON; não manda nada para o servidor e não muda o jogo.
 * ⚠ Ordem no base.html: precisa vir ANTES do site.js. O battle-fx.js chama
 *   AutoCutscene.finished() e espera ela acabar antes de animar o último turno (e o
 *   evolution.js espera o battle-fx), então a evolução só aparece depois da cutscene.
 * ⚠ prefers-reduced-motion: continua durando 10 s, mas sem tremidas, clarões, digitação nem
 *   caminhada; só o texto, a barra e o resultado mudam.
 * ⚠ Sons: Web Audio via window.PokeAudio (site.js); fica mudo se o botão de som estiver desligado.
 */
(function () {
  'use strict';

  const ENCOUNTER_MS = 10000;               // ⚠ pedido do usuário: 10 s por batalha automática
  const BEATS_MS = [1700, 3300, 4900, 6500];  // impactos com frase genérica
  const RESULT_MS = 8000;                   // a partir daqui mostra o resultado do encontro
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));
  const pick = (list) => list[Math.floor(Math.random() * list.length)];

  const INTROS = ['Um Pokémon selvagem apareceu!', 'Algo se mexe no mato alto!', 'Um selvagem bloqueia o caminho!'];
  const PHRASES = [
    'Um golpe crítico!', 'Foi super efetivo!', 'Não foi muito efetivo...', 'O selvagem contra-ataca!',
    'Sua equipe avança!', 'Errou o golpe!', 'Que pancada!', 'O selvagem resiste!',
    'A batalha esquenta!', 'Um golpe certeiro!', 'Os dois se encaram...',
  ];
  // Resultado de cada encontro. 'ended' = o selvagem foi mandado embora (Roar, Whirlwind...).
  const RESULTS = {
    won: { title: 'VITÓRIA!', text: 'O selvagem desmaiou! Vitória!' },
    lost: { title: 'DERROTA', text: 'Sua equipe desmaiou... Derrota.' },
    captured: { title: 'CAPTURA!', text: 'Pegou! O selvagem foi capturado!' },
    fled: { title: 'FUGIU', text: 'Sua equipe fugiu da batalha!' },
    ended: { title: 'FIM', text: 'O selvagem foi embora!' },
  };
  const SCENES = ['field', 'ball', 'map'];

  // Silhueta genérica de criatura (não é nenhum pokémon de verdade). Cor = currentColor.
  const SILHOUETTE = '<svg viewBox="0 0 100 90" aria-hidden="true"><path fill="currentColor" d="M22 30 12 4l22 16q16-6 32 0L88 4 78 30q10 14 6 32-4 20-34 24-30-4-34-24-4-18 6-32Z"/>'
    + '<path fill="#fff" opacity=".85" d="M34 40h8v8h-8zM58 40h8v8h-8z"/></svg>';

  // ---------- sons (bem baixinhos, estilo 8 bits) ----------
  function audio() {
    return window.PokeAudio ? window.PokeAudio.context() : null;
  }
  function note(ac, frequency, start, length, type, volume, endFrequency) {
    const oscillator = ac.createOscillator();
    const gain = ac.createGain();
    oscillator.type = type || 'square';
    oscillator.frequency.setValueAtTime(frequency, start);
    if (endFrequency) oscillator.frequency.exponentialRampToValueAtTime(endFrequency, start + length);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(volume || 0.03, start + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + length);
    oscillator.connect(gain).connect(ac.destination);
    oscillator.start(start);
    oscillator.stop(start + length + 0.02);
  }
  function playImpact(strong) {
    const ac = audio();
    if (!ac) return;
    const t = ac.currentTime;
    note(ac, strong ? 220 : 180, t, 0.18, 'square', 0.045, 50);
    note(ac, 90, t + 0.02, 0.2, 'triangle', 0.05, 40);
  }
  function playBlip() {
    const ac = audio();
    if (ac) note(ac, 880, ac.currentTime, 0.03, 'square', 0.012);
  }
  function playAlert() {
    const ac = audio();
    if (!ac) return;
    note(ac, 988, ac.currentTime, 0.08, 'square', 0.03);
    note(ac, 1319, ac.currentTime + 0.09, 0.12, 'square', 0.03);
  }
  function playResult(outcome) {
    const ac = audio();
    if (!ac) return;
    const t = ac.currentTime;
    const tunes = {
      won: [523, 659, 784, 1047],
      captured: [784, 659, 784, 1047, 1319],
      lost: [392, 330, 262, 196],
      fled: [523, 440, 349],
      ended: [523, 440, 349],
    };
    (tunes[outcome] || tunes.fled).forEach((frequency, i) => note(ac, frequency, t + i * 0.13, 0.16, 'square', 0.035));
  }

  // ---------- montagem do HTML ----------
  function element(tag, className, html) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (html) node.innerHTML = html;
    return node;
  }

  function buildOverlay(total) {
    const overlay = element('div', 'auto-cutscene');
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-label', 'Auto-batalha em andamento');
    overlay.tabIndex = -1;
    const frame = element('div', 'auto-cutscene__frame');
    const top = element('div', 'auto-cutscene__top');
    const count = element('span', 'auto-cutscene__count');
    const status = element('span', 'auto-cutscene__status', 'BATALHANDO...');
    top.append(count, status);
    const bar = element('div', 'auto-cutscene__bar');
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-label', 'Tempo do encontro');
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    const fill = element('span', 'auto-cutscene__bar-fill');
    bar.append(fill);
    const stage = element('div', 'auto-cutscene__stage');
    stage.setAttribute('aria-hidden', 'true');
    const text = element('p', 'auto-cutscene__text');
    text.setAttribute('aria-live', 'polite');
    const line = element('span', 'auto-cutscene__line');
    text.append(line, element('span', 'auto-cutscene__arrow', '▼'));
    text.lastChild.setAttribute('aria-hidden', 'true');
    const flash = element('div', 'auto-cutscene__flash');
    frame.append(top, bar, stage, text, flash);
    overlay.append(frame);
    return { overlay, frame, count, status, bar, fill, stage, line, flash, total };
  }

  // Cena 1: duas silhuetas no campo verde
  function buildField(stage) {
    stage.append(element('div', 'auto-cutscene__pad auto-cutscene__pad--foe'),
      element('div', 'auto-cutscene__pad auto-cutscene__pad--ally'),
      element('div', 'auto-cutscene__mon auto-cutscene__mon--foe', SILHOUETTE),
      element('div', 'auto-cutscene__mon auto-cutscene__mon--ally', SILHOUETTE));
    const foe = stage.querySelector('.auto-cutscene__mon--foe');
    const ally = stage.querySelector('.auto-cutscene__mon--ally');
    return {
      beat(i) {
        const [attacker, target] = i % 2 === 0 ? [ally, foe] : [foe, ally];
        retrigger(attacker, 'is-attack', 350);
        window.setTimeout(() => retrigger(target, 'is-hit', 200), 180);
      },
    };
  }

  // Cena 2: pokébola girando/balançando no centro, faíscas e cores de tipos ao fundo
  function buildBall(stage) {
    const ball = element('div', 'auto-cutscene__ball',
      '<span class="auto-cutscene__ball-top"></span><span class="auto-cutscene__ball-bottom"></span><span class="auto-cutscene__ball-button"></span>');
    const sparks = element('div', 'auto-cutscene__sparks');
    for (let i = 0; i < 8; i++) {
      const spark = element('span', 'auto-cutscene__spark');
      spark.style.setProperty('--a', `${i * 45 + 20}deg`);
      sparks.append(spark);
    }
    stage.append(element('div', 'auto-cutscene__types'), sparks, ball);
    return {
      beat() {
        retrigger(ball, 'is-hit', 350);
        sparks.querySelectorAll('.auto-cutscene__spark').forEach((spark) => retrigger(spark, 'is-on', 600));
      },
    };
  }

  // Cena 4: mini mapa pixelado; o ícone da equipe anda pela trilha e "!" de batalha explodem
  function buildMap(stage) {
    const cols = 12;
    const rows = 7;
    // trilha em zigue-zague: linha 1 →, desce, linha 3 ←, desce, linha 5 →
    const path = [];
    for (let x = 1; x <= 10; x++) path.push([x, 1]);
    path.push([10, 2]);
    for (let x = 10; x >= 1; x--) path.push([x, 3]);
    path.push([1, 4]);
    for (let x = 1; x <= 10; x++) path.push([x, 5]);
    const onPath = new Set(path.map(([x, y]) => `${x},${y}`));
    const map = element('div', 'auto-cutscene__map');
    map.style.setProperty('--cols', cols);
    map.style.setProperty('--rows', rows);
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        let kind = 'grass';
        if (onPath.has(`${x},${y}`)) kind = 'path';
        else if (y === 0 || y === rows - 1 || x === 0 || x === cols - 1) kind = Math.random() < 0.7 ? 'tree' : 'grass';
        else if (x >= 4 && x <= 6 && (y === 2 || y === 4)) kind = 'water';
        else kind = Math.random() < 0.5 ? 'tall' : 'grass';
        map.append(element('span', `auto-cutscene__tile auto-cutscene__tile--${kind}`));
      }
    }
    const hero = element('div', 'auto-cutscene__hero',
      '<span class="auto-cutscene__hero-icon"></span><span class="auto-cutscene__alert">!</span>');
    hero.style.setProperty('--cols', cols);
    hero.style.setProperty('--rows', rows);
    stage.append(map, hero);

    let index = 0;
    const place = () => {
      const [x, y] = path[index];
      hero.style.setProperty('--x', x);
      hero.style.setProperty('--y', y);
    };
    place();
    // anda um quadrado a cada ~300 ms até o resultado (parado com menos movimento)
    const walker = reduceMotion ? null : window.setInterval(() => {
      index = Math.min(index + 1, path.length - 1);
      place();
    }, Math.floor(RESULT_MS / path.length));
    return {
      beat() {
        playAlert();
        retrigger(hero, 'is-alert', 700);
      },
      result() {
        if (walker) window.clearInterval(walker);
        hero.classList.add('is-alert');
      },
      stop() {
        if (walker) window.clearInterval(walker);
      },
    };
  }

  // Liga uma classe por um tempo, reiniciando a animação se ela já estava ligada.
  function retrigger(node, className, ms) {
    if (!node) return;
    node.classList.remove(className);
    void node.offsetWidth;
    node.classList.add(className);
    window.setTimeout(() => node.classList.remove(className), ms);
  }

  // Escreve o texto letra por letra (de uma vez se o usuário pediu menos movimento).
  let typingTimer = null;
  function typeText(target, text) {
    window.clearInterval(typingTimer);
    if (reduceMotion) {
      target.textContent = text;
      return;
    }
    target.textContent = '';
    let i = 0;
    typingTimer = window.setInterval(() => {
      i += 1;
      target.textContent = text.slice(0, i);
      if (i % 3 === 0) playBlip();
      if (i >= text.length) window.clearInterval(typingTimer);
    }, 28);
  }

  // ---------- um encontro (10 s) ----------
  async function playEncounter(ui, scene, outcome, label, number, token) {
    const alive = () => token === runToken;
    ui.frame.dataset.scene = scene;
    ui.frame.dataset.outcome = outcome;
    ui.frame.classList.remove('is-result');
    ui.stage.replaceChildren();
    const sceneApi = scene === 'field' ? buildField(ui.stage) : scene === 'ball' ? buildBall(ui.stage) : buildMap(ui.stage);
    const result = element('div', 'auto-cutscene__result');
    const info = RESULTS[outcome] || { title: (label || 'FIM').toUpperCase(), text: `${label || 'Fim'}!` };
    result.textContent = info.title;
    ui.stage.append(result);
    ui.count.textContent = `ENCONTRO ${number}/${ui.total}`;
    ui.status.textContent = 'BATALHANDO...';
    typeText(ui.line, pick(INTROS));

    const started = performance.now();
    const tick = () => {
      const elapsed = Math.min(ENCOUNTER_MS, performance.now() - started);
      const percent = Math.round((elapsed / ENCOUNTER_MS) * 100);
      ui.fill.style.width = `${percent}%`;
      ui.bar.setAttribute('aria-valuenow', percent);
      if (elapsed < RESULT_MS) {
        // texto do status com reticências animadas / contagem (serve também sem movimento)
        const left = Math.ceil((RESULT_MS - elapsed) / 1000);
        ui.status.textContent = `BATALHANDO${'.'.repeat(1 + (Math.floor(elapsed / 400) % 3))} ${left}s`;
      }
    };
    tick();
    const ticker = window.setInterval(tick, 250);

    const timers = BEATS_MS.map((at, i) => window.setTimeout(() => {
      if (!alive()) return;
      typeText(ui.line, pick(PHRASES));
      sceneApi.beat(i);
      playImpact(i === BEATS_MS.length - 1);
      if (!reduceMotion) {
        retrigger(ui.frame, 'is-shake', 300);
        retrigger(ui.flash, 'is-on', 250);
      }
    }, at));
    timers.push(window.setTimeout(() => {
      if (!alive()) return;
      ui.frame.classList.add('is-result');
      ui.status.textContent = info.title;
      if (sceneApi.result) sceneApi.result();
      typeText(ui.line, info.text);
      playResult(outcome);
      if (!reduceMotion) retrigger(ui.flash, 'is-on', 250);
    }, RESULT_MS));

    await sleep(ENCOUNTER_MS);
    window.clearInterval(ticker);
    timers.forEach((id) => window.clearTimeout(id));
    if (sceneApi.stop) sceneApi.stop();
  }

  // ---------- controle (uma cutscene por página) ----------
  let runToken = 0;
  let cleanup = null;        // tira o overlay e devolve a página (null = nada tocando)

  const PAGE_PARTS = ['.site-header', '.site-main', '.site-footer'];
  function setPageInert(on) {
    PAGE_PARTS.forEach((selector) => {
      const node = document.querySelector(selector);
      if (node) node.inert = on;
    });
  }

  // Começa a cutscene da página (se houver JSON) e devolve a Promise dela. Chamar de novo
  // devolve a mesma Promise (ela fica guardada no próprio <script> de dados).
  // ⚠ O site.js chama BattleFx.play() ANTES de disparar 'site:navigated', por isso o
  //   battle-fx pode ser o primeiro a chamar isto numa página nova: não dependa da ordem.
  function start() {
    const dataElement = document.getElementById('auto-cutscene-data');
    if (!dataElement) return Promise.resolve();
    if (dataElement.cutscenePromise) return dataElement.cutscenePromise;
    let scenes = [];
    try {
      scenes = JSON.parse(dataElement.textContent);
    } catch {}
    if (!Array.isArray(scenes) || !scenes.length) {
      dataElement.cutscenePromise = Promise.resolve();
      return dataElement.cutscenePromise;
    }

    if (cleanup) cleanup();   // sobrou uma de outra página (não deveria): some com ela
    const token = ++runToken;
    dataElement.cutscenePromise = (async () => {
      const ui = buildOverlay(scenes.length);
      const previousFocus = document.activeElement;
      document.body.append(ui.overlay);
      setPageInert(true);
      ui.overlay.focus();
      cleanup = () => {
        window.clearInterval(typingTimer);
        ui.overlay.remove();
        setPageInert(false);
        cleanup = null;
        if (previousFocus && previousFocus.focus && document.contains(previousFocus)) previousFocus.focus();
      };
      // ordem das cenas: começa numa sorteada e vai alternando (nunca repete seguida)
      const offset = Math.floor(Math.random() * SCENES.length);
      for (let i = 0; i < scenes.length && token === runToken; i++) {
        const { outcome, label } = scenes[i] || {};
        await playEncounter(ui, SCENES[(offset + i) % SCENES.length], outcome, label, i + 1, token);
      }
      if (token === runToken && cleanup) cleanup();
    })();
    return dataElement.cutscenePromise;
  }

  // Trocou de página sem recarregar (site.js): para a cutscene antiga (se a página nova não
  // tiver uma) e começa a da página nova, se houver.
  document.addEventListener('site:navigated', () => {
    if (!document.getElementById('auto-cutscene-data') && cleanup) {
      runToken++;
      cleanup();
    }
    start();
  });

  // finished(): Promise que termina quando a cutscene da página acabar (já resolvida se não houver).
  window.AutoCutscene = { finished: start };
  start();   // script com defer: o HTML já está pronto aqui
})();
