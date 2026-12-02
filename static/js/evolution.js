/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
/*
 * Momento da evolução (estilo jogos clássicos).
 *
 * Como funciona:
 * - A página traz o bloco templates/_evolution_moment.html e um <script id="evolution-data">
 *   (JSON com os passos: de qual espécie, para qual, golpes novos).
 * - Na tela de batalha, espera a animação do último turno (BattleFx.finished) acabar.
 * - Para cada passo: "X está evoluindo!", as duas formas viram silhuetas brancas
 *   e se alternam cada vez mais rápido (CSS), toca uma musiquinha; no fim aparece
 *   a forma nova, toca o cry dela e mostra os golpes novos.
 * - Cada evolução só é mostrada uma vez (sessionStorage), mesmo recarregando a página.
 * - Roda de novo quando o site.js troca de página sem recarregar (evento site:navigated).
 */
(function () {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));
  const pretty = (name) => (name || '').replace(/-/g, ' ');

  // Arpejo subindo, repetido enquanto o pokemon brilha (Web Audio, respeita o botão de som)
  function playEvolutionJingle(seconds) {
    const ac = window.PokeAudio ? window.PokeAudio.context() : null;
    if (!ac) return;
    const notes = [392, 494, 587, 784];
    const step = 0.16;
    const total = Math.floor(seconds / step);
    for (let i = 0; i < total; i++) {
      const start = ac.currentTime + i * step;
      const oscillator = ac.createOscillator();
      const gain = ac.createGain();
      oscillator.type = 'square';
      oscillator.frequency.value = notes[i % notes.length] * (1 + Math.floor(i / 8) * 0.06);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(0.03, start + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + step * 0.9);
      oscillator.connect(gain).connect(ac.destination);
      oscillator.start(start);
      oscillator.stop(start + step);
    }
  }

  async function run() {
    const root = document.querySelector('[data-evolution]');
    const dataElement = document.getElementById('evolution-data');
    if (!root || !dataElement || root.dataset.started) return;
    root.dataset.started = 'true';

    let steps = [];
    try {
      steps = JSON.parse(dataElement.textContent);
    } catch {}
    if (!steps.length) return;

    const key = `evolution-seen-${root.dataset.evolutionKey}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, '1');
    } catch {}

    // Na batalha: primeiro termina a animação do turno, depois a evolução
    if (document.querySelector('[data-battle]') && window.BattleFx && window.BattleFx.finished) {
      await window.BattleFx.finished();
      await sleep(reduceMotion ? 0 : 1000);
    }
    if (!document.body.contains(root)) return;   // trocou de página enquanto esperava

    const title = root.querySelector('[data-evolution-title]');
    const stage = root.querySelector('[data-evolution-stage]');
    const from = root.querySelector('[data-evolution-from]');
    const to = root.querySelector('[data-evolution-to]');
    const moves = root.querySelector('[data-evolution-moves]');
    const close = root.querySelector('[data-evolution-close]');
    const nickname = root.dataset.evolutionName;

    root.hidden = false;
    for (let i = 0; i < steps.length; i++) {
      const step = steps[i];
      const name = nickname || pretty(step.de.nome);
      title.textContent = `O quê? ${name} está evoluindo!`;
      moves.textContent = '';
      from.src = step.de.sprite;
      from.alt = pretty(step.de.nome);
      to.src = step.para.sprite;
      to.alt = pretty(step.para.nome);
      stage.classList.remove('is-done', 'is-evolving');
      void stage.offsetWidth;   // reinicia a animação CSS no próximo passo

      if (!reduceMotion) {
        await sleep(900);
        stage.classList.add('is-evolving');
        playEvolutionJingle(4);
        await sleep(4000);
      }
      stage.classList.remove('is-evolving');
      stage.classList.add('is-done');
      title.textContent = `Parabéns! ${name} evoluiu para ${pretty(step.para.nome)}!`;
      if (step.golpes_novos && step.golpes_novos.length) {
        moves.textContent = `Golpes novos: ${step.golpes_novos.map(pretty).join(', ')}.`;
      }
      if (window.PokeAudio && window.PokeAudio.playCry && step.para.cry) window.PokeAudio.playCry(step.para.cry);
      if (i < steps.length - 1) await sleep(reduceMotion ? 1500 : 2500);
    }

    close.hidden = false;
    close.focus();
    close.addEventListener('click', () => { root.hidden = true; }, { once: true });
    root.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') root.hidden = true;
    });
  }

  run();
  document.addEventListener('site:navigated', run);
})();
