/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
/*
 * Animação da cura no Centro (/centro-pokemon/). Cena: pokedex/_heal_center_scene.html
 * (SVG de pokedex/templatetags/heal_center_art.py), estilos em static/css/heal-center.css.
 *
 * Como funciona:
 * 1. Clicou em CURAR: este arquivo escuta o 'submit' na fase de captura (antes do site.js),
 *    marca a cena como ocupada e desliga os botões. Um 2º clique enquanto espera o servidor
 *    é barrado aqui. (A trava de verdade continua no servidor: heal_now() relê com
 *    select_for_update e não cobra duas vezes.)
 * 2. O site.js manda o POST; a view cura (ou recusa) e marca na sessão quantos curou.
 * 3. O GET seguinte do Centro consome a marca e manda data-heal-count="N" na cena. Só então
 *    a animação toca: pokébolas entram uma a uma na máquina, tudo pisca com um jingle,
 *    a médica avisa que acabou e se despede. Recarregar a página NÃO repete.
 *
 * ⚠ Só visual: o resultado já foi decidido e salvo no servidor antes da animação.
 * ⚠ Navegação parcial (site.js): este arquivo é carregado uma vez no base.html e reage ao
 *   evento 'site:navigated'. Não use DOMContentLoaded sozinho.
 * ⚠ prefers-reduced-motion: as pokébolas aparecem juntas, nada pisca; só o texto muda.
 * ⚠ Sons: Web Audio via window.PokeAudio (site.js); mudo se o botão de som estiver desligado.
 *   O jingle é uma melodia própria (arpejo simples), não é música de nenhum jogo.
 */
(function () {
  'use strict';

  const MAX_BALLS = 6;           // vagas da máquina (SLOTS em heal_center_art.py)
  const PLACE_MS = 420;          // intervalo entre uma pokébola e outra
  const HEAL_MS = 2300;          // máquina piscando
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

  const TEXT = {
    receiving: 'Certo! Me dê um instante...',
    placing: 'Vou colocar seus Pokémon na máquina.',
    healing: '♪ Cuidando de todos...',
    done: 'Pronto! Seus Pokémon estão em plena forma.',
    bye: 'Volte sempre que precisar!',
  };

  // ---------- sons 8 bits, bem baixinhos ----------
  function audio() {
    return window.PokeAudio ? window.PokeAudio.context() : null;
  }
  function note(ac, frequency, start, length, volume) {
    const oscillator = ac.createOscillator();
    const gain = ac.createGain();
    oscillator.type = 'square';
    oscillator.frequency.setValueAtTime(frequency, start);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(volume, start + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + length);
    oscillator.connect(gain).connect(ac.destination);
    oscillator.start(start);
    oscillator.stop(start + length + 0.02);
  }
  function playPlace(index) {
    const ac = audio();
    if (ac) note(ac, 520 + index * 60, ac.currentTime, 0.07, 0.02);
  }
  function playJingle() {
    const ac = audio();
    if (!ac) return;
    // arpejo próprio: dó-mi-sol-dó, sol-dó (sobe e termina na tônica)
    const notes = [523, 659, 784, 1047, 784, 1047];
    const lengths = [0.16, 0.16, 0.16, 0.32, 0.16, 0.5];
    let t = ac.currentTime;
    notes.forEach((frequency, i) => {
      note(ac, frequency, t, lengths[i], 0.025);
      t += lengths[i] + 0.03;
    });
  }
  function playDone() {
    const ac = audio();
    if (!ac) return;
    note(ac, 1319, ac.currentTime, 0.12, 0.02);
    note(ac, 1568, ac.currentTime + 0.12, 0.2, 0.02);
  }

  // ---------- ajudantes ----------
  function say(scene, key) {
    const box = scene.querySelector('[data-heal-text]');
    if (box) box.textContent = TEXT[key];
  }
  // Enquanto a animação toca, lista e botões ficam inert (não dá para clicar nem focar).
  function lockPage(locked) {
    document.querySelectorAll('[data-heal-lock]').forEach((element) => { element.inert = locked; });
  }

  async function play(scene, count) {
    const balls = [...scene.querySelectorAll('.hc-ball')].slice(0, Math.min(count, MAX_BALLS));
    scene.dataset.busy = '1';
    lockPage(true);
    try {
      say(scene, 'placing');
      if (reduceMotion) {
        balls.forEach((ball) => ball.classList.add('is-in'));
        await sleep(900);
      } else {
        await sleep(500);
        for (let i = 0; i < balls.length; i += 1) {
          if (!scene.isConnected) return;   // saiu da página no meio
          balls[i].classList.add('is-in');
          playPlace(i);
          await sleep(PLACE_MS);
        }
      }
      say(scene, 'healing');
      scene.classList.add('is-healing');
      playJingle();
      await sleep(reduceMotion ? 1200 : HEAL_MS);
      if (!scene.isConnected) return;
      scene.classList.remove('is-healing');
      scene.classList.add('is-done');
      balls.forEach((ball) => ball.classList.remove('is-in'));   // devolvidas ao treinador
      playDone();
      say(scene, 'done');
      await sleep(1600);
      if (!scene.isConnected) return;
      scene.classList.add('is-bowing');
      say(scene, 'bye');
      await sleep(900);
      scene.classList.remove('is-bowing', 'is-done');
    } finally {
      lockPage(false);
      delete scene.dataset.busy;
    }
  }

  function init() {
    const scene = document.querySelector('[data-heal-scene]');
    if (!scene || scene.dataset.ready) return;
    scene.dataset.ready = '1';
    const count = Number.parseInt(scene.dataset.healCount, 10) || 0;
    if (count > 0) play(scene, count);
  }

  // Clique em CURAR (fase de captura: roda antes do listener do site.js).
  document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.matches('[data-heal-form]')) return;
    const scene = document.querySelector('[data-heal-scene]');
    if (scene && scene.dataset.busy) {
      // já está esperando o servidor (ou a animação está tocando): ignora o 2º clique
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (scene) {
      scene.dataset.busy = '1';
      scene.classList.add('is-receiving');
      say(scene, 'receiving');
    }
    // ⚠ Desliga os botões só depois que o site.js montou o FormData (no mesmo clique).
    //   O id do pokémon vai num <input hidden>, então isso não muda o que é enviado.
    window.setTimeout(() => {
      document.querySelectorAll('[data-heal-form] button').forEach((button) => { button.disabled = true; });
    }, 0);
  }, true);

  document.addEventListener('site:navigated', init);
  init();
})();
