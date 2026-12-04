/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
/*
 * Efeitos de ataque da tela de batalha: animação e som de cada tipo de golpe.
 *
 * Como funciona:
 * - A view manda os golpes do último turno num <script id="battle-turn-animation"> (JSON).
 * - O site.js chama BattleFx.play() sempre que a tela de batalha aparece.
 * - Para cada golpe: o atacante avança, o efeito do tipo aparece no alvo, toca o som
 *   do tipo, o alvo treme e a barra de HP desce. As frases do texto aparecem junto.
 * - Os sons são sintetizados com a Web Audio API (estilo retrô), sem arquivos de áudio.
 * - Cada turno só é animado uma vez (recarregar a página não repete).
 */
(function () {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

  // Volume geral dos sons de ataque (1 = original). Aumentado em 50% a pedido.
  const ATTACK_VOLUME = 1.5;

  // ---------- sons ----------

  function audioContext() {
    return window.PokeAudio ? window.PokeAudio.context() : null;
  }

  // Um "bipe" com frequência que vai de `from` até `to`.
  function osc(ac, { type = 'square', from, to = from, dur = 0.2, vol = 0.04, at = 0 }) {
    const start = ac.currentTime + at;
    const oscillator = ac.createOscillator();
    const gain = ac.createGain();
    oscillator.type = type;
    oscillator.frequency.setValueAtTime(from, start);
    oscillator.frequency.exponentialRampToValueAtTime(Math.max(20, to), start + dur);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(vol * ATTACK_VOLUME, start + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + dur);
    oscillator.connect(gain).connect(ac.destination);
    oscillator.start(start);
    oscillator.stop(start + dur + 0.02);
  }

  // Um chiado (ruído) passando por um filtro: bom para fogo, vento, terra, pancadas.
  function noise(ac, { dur = 0.3, vol = 0.05, filter = 'lowpass', freq = 1200, to = freq, q = 1, at = 0 }) {
    const start = ac.currentTime + at;
    const buffer = ac.createBuffer(1, Math.ceil(ac.sampleRate * dur), ac.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
    const source = ac.createBufferSource();
    source.buffer = buffer;
    const biquad = ac.createBiquadFilter();
    biquad.type = filter;
    biquad.Q.value = q;
    biquad.frequency.setValueAtTime(freq, start);
    biquad.frequency.exponentialRampToValueAtTime(Math.max(20, to), start + dur);
    const gain = ac.createGain();
    gain.gain.setValueAtTime(vol * ATTACK_VOLUME, start);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + dur);
    source.connect(biquad).connect(gain).connect(ac.destination);
    source.start(start);
    source.stop(start + dur + 0.02);
  }

  // Volumes baixos de propósito: ficam abaixo da música de batalha.
  const TYPE_SOUNDS = {
    normal: (ac) => {
      noise(ac, { dur: 0.12, freq: 1800, vol: 0.06 });
      osc(ac, { from: 220, to: 110, dur: 0.12, vol: 0.03 });
    },
    fire: (ac) => {
      noise(ac, { dur: 0.6, freq: 500, to: 2400, vol: 0.07 });
      osc(ac, { type: 'sawtooth', from: 120, to: 260, dur: 0.5, vol: 0.02 });
    },
    water: (ac) => {
      [0, 0.08, 0.16, 0.24].forEach((at, i) => osc(ac, { type: 'sine', from: 300 + i * 80, to: 900 + i * 120, dur: 0.09, vol: 0.05, at }));
      noise(ac, { dur: 0.4, filter: 'bandpass', freq: 900, vol: 0.03 });
    },
    electric: (ac) => {
      for (let i = 0; i < 8; i++) osc(ac, { from: i % 2 ? 1800 : 900, to: i % 2 ? 1200 : 1600, dur: 0.04, vol: 0.025, at: i * 0.04 });
      noise(ac, { dur: 0.3, filter: 'highpass', freq: 3000, vol: 0.03 });
    },
    grass: (ac) => {
      [0, 0.07, 0.14].forEach((at) => noise(ac, { dur: 0.1, filter: 'bandpass', freq: 2500, to: 4000, vol: 0.05, at }));
      osc(ac, { type: 'triangle', from: 500, to: 700, dur: 0.25, vol: 0.02 });
    },
    ice: (ac) => {
      [1568, 2093, 2637, 3136].forEach((from, i) => osc(ac, { type: 'triangle', from, dur: 0.18, vol: 0.03, at: i * 0.06 }));
      noise(ac, { dur: 0.2, filter: 'highpass', freq: 5000, vol: 0.025, at: 0.2 });
    },
    fighting: (ac) => {
      osc(ac, { from: 160, to: 50, dur: 0.15, vol: 0.06 });
      noise(ac, { dur: 0.1, freq: 900, vol: 0.08 });
      osc(ac, { from: 180, to: 60, dur: 0.15, vol: 0.05, at: 0.18 });
      noise(ac, { dur: 0.1, freq: 900, vol: 0.08, at: 0.18 });
    },
    poison: (ac) => {
      [0, 0.1, 0.2].forEach((at, i) => osc(ac, { type: 'sine', from: 200 - i * 30, to: 420, dur: 0.12, vol: 0.05, at }));
      osc(ac, { type: 'sawtooth', from: 90, to: 70, dur: 0.4, vol: 0.015 });
    },
    ground: (ac) => {
      noise(ac, { dur: 0.7, freq: 180, to: 60, vol: 0.12 });
      osc(ac, { type: 'sine', from: 70, to: 40, dur: 0.6, vol: 0.08 });
    },
    flying: (ac) => {
      noise(ac, { dur: 0.45, filter: 'bandpass', freq: 600, to: 3000, q: 2, vol: 0.08 });
    },
    psychic: (ac) => {
      // duas notas quase iguais criam aquele "uó-uó" ondulante
      osc(ac, { type: 'sine', from: 400, to: 1200, dur: 0.5, vol: 0.035 });
      osc(ac, { type: 'sine', from: 407, to: 1215, dur: 0.5, vol: 0.035 });
    },
    bug: (ac) => {
      for (let i = 0; i < 10; i++) osc(ac, { type: 'sawtooth', from: 600 + (i % 3) * 90, dur: 0.035, vol: 0.02, at: i * 0.035 });
    },
    rock: (ac) => {
      [0, 0.12, 0.24].forEach((at) => {
        noise(ac, { dur: 0.12, freq: 500, vol: 0.09, at });
        osc(ac, { from: 120, to: 60, dur: 0.1, vol: 0.04, at });
      });
    },
    ghost: (ac) => {
      osc(ac, { type: 'sine', from: 500, to: 250, dur: 0.8, vol: 0.035 });
      osc(ac, { type: 'triangle', from: 520, to: 240, dur: 0.8, vol: 0.02 });
    },
    dragon: (ac) => {
      osc(ac, { type: 'sawtooth', from: 90, to: 180, dur: 0.6, vol: 0.04 });
      noise(ac, { dur: 0.6, freq: 400, to: 1500, vol: 0.05 });
    },
    dark: (ac) => {
      noise(ac, { dur: 0.15, filter: 'highpass', freq: 2000, to: 600, vol: 0.07 });
      osc(ac, { type: 'sawtooth', from: 220, to: 70, dur: 0.3, vol: 0.03 });
    },
    steel: (ac) => {
      [880, 1320, 1760].forEach((from) => osc(ac, { type: 'triangle', from, dur: 0.5, vol: 0.025 }));
      noise(ac, { dur: 0.06, filter: 'highpass', freq: 4000, vol: 0.05 });
    },
    fairy: (ac) => {
      [1319, 1568, 2093, 2637].forEach((from, i) => osc(ac, { type: 'sine', from, dur: 0.2, vol: 0.03, at: i * 0.07 }));
    },
  };

  function playTypeSound(type) {
    const ac = audioContext();
    if (!ac) return;
    (TYPE_SOUNDS[type] || TYPE_SOUNDS.normal)(ac);
  }

  function playHitSound(critical) {
    const ac = audioContext();
    if (!ac) return;
    noise(ac, { dur: 0.08, freq: 700, vol: 0.06 });
    if (critical) osc(ac, { from: 1400, to: 2200, dur: 0.12, vol: 0.03, at: 0.05 });
  }

  // Pokébola: "tic" de cada balançada e o "clique" quando captura.
  function playBallShake(at = 0) {
    const ac = audioContext();
    if (!ac) return;
    noise(ac, { dur: 0.05, filter: 'bandpass', freq: 1800, q: 4, vol: 0.06, at });
    osc(ac, { type: 'square', from: 300, to: 220, dur: 0.06, vol: 0.02, at });
  }

  function playBallClick() {
    const ac = audioContext();
    if (!ac) return;
    osc(ac, { type: 'square', from: 1046, dur: 0.06, vol: 0.03 });
    osc(ac, { type: 'square', from: 1568, dur: 0.12, vol: 0.03, at: 0.07 });
  }

  // Desmaio: notas descendo devagar.
  function playFaintSound() {
    const ac = audioContext();
    if (!ac) return;
    [523, 392, 330, 262].forEach((from, i) => osc(ac, { type: 'triangle', from, to: from * 0.92, dur: 0.22, vol: 0.035, at: i * 0.16 }));
  }

  // ---------- animação ----------

  function setHp(side, hp) {
    const fill = side.querySelector('.battle-hp__fill');
    if (!fill) return;
    const max = Number(fill.dataset.maxHp) || 1;
    const percent = Math.max(0, Math.round((hp / max) * 100));
    fill.style.setProperty('--hp', `${percent}%`);
    fill.classList.remove('battle-hp__fill--high', 'battle-hp__fill--mid', 'battle-hp__fill--low');
    fill.classList.add(percent > 50 ? 'battle-hp__fill--high' : percent > 20 ? 'battle-hp__fill--mid' : 'battle-hp__fill--low');
    const numbers = side.querySelector('.battle-hp__numbers');
    if (numbers) numbers.textContent = `${hp} / ${max}`;
    side.classList.toggle('is-fainted', hp <= 0);
  }

  // Troca o pokemon mostrado no card (equipe: quem desmaiou -> quem entrou no lugar)
  function showCard(side, card) {
    if (!side || !card) return;
    const img = side.querySelector('.battle-sprite img');
    if (img && card.sprite) { img.src = card.sprite; img.alt = card.alt || ''; }
    const title = side.querySelector('.battle-card__title strong');
    if (title) title.textContent = card.name;
    const level = side.querySelector('.battle-card__title span');
    if (level) level.textContent = `NV. ${card.level}`;
    const fill = side.querySelector('.battle-hp__fill');
    if (fill) fill.dataset.maxHp = card.max_hp;
  }

  // Liga uma classe, espera a animação e desliga (reiniciando se já estava ligada).
  function flash(element, className, ms) {
    if (!element) return;
    element.classList.remove(className);
    void element.offsetWidth;
    element.classList.add(className);
    window.setTimeout(() => element.classList.remove(className), ms);
  }

  async function play() {
    // Botão AUTO: a cutscene de 10 s (auto-cutscene.js) toca antes; o último turno só anima depois.
    if (window.AutoCutscene) await window.AutoCutscene.finished();
    const arena = document.querySelector('[data-battle]');
    const dataElement = document.getElementById('battle-turn-animation');
    if (!arena || !dataElement) return;

    let steps = [];
    try {
      steps = JSON.parse(dataElement.textContent);
    } catch {}
    if (!steps.length) return;

    const key = `battle-fx-${arena.dataset.battleId}-${arena.dataset.battleTurn}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, '1');
    } catch {}
    if (reduceMotion) return;

    const sides = {
      mine: arena.querySelector('[data-side="mine"]'),
      opponent: arena.querySelector('[data-side="opponent"]'),
    };
    const other = (name) => (name === 'mine' ? 'opponent' : 'mine');
    const logLines = Array.from(document.querySelectorAll('.battle-log p'));
    const buttons = Array.from(document.querySelectorAll('.battle-moves button, .battle-actions button, .battle-balls button'));
    const setBothHp = (hp) => {
      ['mine', 'opponent'].forEach((name) => {
        if (sides[name] && hp && hp[name] !== null && hp[name] !== undefined) setHp(sides[name], hp[name]);
      });
    };

    // Volta tudo para como estava ANTES do turno, para animar a partir dali.
    // Se alguém da equipe entrou no fim do turno, começa mostrando quem estava antes.
    const finalCard = sides.mine ? {
      html: sides.mine.querySelector('.battle-card__effects')?.innerHTML,
    } : null;
    const switchStep = steps.find((s) => s.kind === 'switch' && s.from);
    if (switchStep) {
      showCard(sides.mine, switchStep.from);
      const effects = sides.mine && sides.mine.querySelector('.battle-card__effects');
      if (effects) effects.innerHTML = '';   // status/estágios mostrados são de quem entrou
    }
    setBothHp(steps[0].hp_before);
    if (sides.opponent) sides.opponent.classList.remove('is-caught');   // a captura aparece na animação
    logLines.forEach((line) => line.classList.add('is-hidden'));
    // trava os botões durante a animação (e lembra quais já estavam travados, ex.: golpe sem PP)
    const wasDisabled = buttons.map((button) => button.disabled);
    buttons.forEach((button) => { button.disabled = true; });

    for (let i = 0; i < steps.length; i++) {
      const step = steps[i];
      const attacker = sides[step.attacker];
      const target = sides[other(step.attacker)];
      if (!attacker || !target) continue;
      if (logLines[i]) logLines[i].classList.remove('is-hidden');

      // Pokébola: o selvagem entra na bola, ela balança 3 vezes e captura ou ele escapa
      if (step.kind === 'capture') {
        const sprite = target.querySelector('.battle-sprite');
        sprite.classList.add('is-capturing');
        [0.5, 1.0, 1.5].forEach((at) => playBallShake(at));
        await sleep(step.caught ? 2000 : 1300);
        sprite.classList.remove('is-capturing');
        if (step.caught) {
          target.classList.add('is-caught');
          playBallClick();
          await sleep(500);
          if (step.cry_url && window.PokeAudio) window.PokeAudio.playCry(step.cry_url);
          await sleep(700);
        } else {
          flash(sprite, 'is-breakout', 450);
          await sleep(600);
        }
        continue;
      }

      // Equipe: o próximo pokemon entra no lugar de quem desmaiou
      if (step.kind === 'switch') {
        showCard(attacker, step.to);
        const effects = attacker.querySelector('.battle-card__effects');
        if (effects && finalCard) effects.innerHTML = finalCard.html || '';
        setBothHp(step.hp_after);
        flash(attacker.querySelector('.battle-sprite'), 'is-attacking', 350);
        await sleep(900);
        continue;
      }

      // Não conseguiu agir (dormindo, paralisado...) ou só um aviso (acordou): só o texto
      if (step.kind === 'cant_move' || step.kind === 'info') {
        await sleep(900);
        continue;
      }

      // Queimadura ou veneno no fim do turno: quem sofre treme e perde HP
      if (step.kind === 'residual') {
        playHitSound(false);
        flash(attacker.querySelector('.battle-sprite'), 'is-hit', 500);
        setBothHp(step.hp_after);
        await sleep(900);
        await faintPause(step);
        continue;
      }

      flash(attacker.querySelector('.battle-sprite'), 'is-attacking', 350);
      await sleep(220);

      if (!step.hit) {
        flash(target.querySelector('.battle-sprite'), 'is-dodging', 450);
        await sleep(650);
        continue;
      }

      // Golpe que mira em quem usa (ex.: Swords Dance): o efeito aparece no próprio atacante
      const fxSide = step.self_target ? attacker : target;
      const fx = fxSide.querySelector('.battle-fx');
      if (fx) {
        fx.className = `battle-fx battle-fx--${step.type}`;
        flash(fx, 'is-playing', 900);
      }
      playTypeSound(step.type);
      await sleep(550);

      if (step.damage > 0) {
        playHitSound(step.critical);
        flash(target.querySelector('.battle-sprite'), 'is-hit', 500);
        if (step.critical) flash(arena, 'is-critical', 300);
      }
      setBothHp(step.hp_after);   // dano, dreno, recuo e cura de uma vez
      await sleep(750);
      await faintPause(step);
    }

    logLines.forEach((line) => line.classList.remove('is-hidden'));
    buttons.forEach((button, index) => { button.disabled = wasDisabled[index]; });
  }

  // Se alguém desmaiou nesse passo: som de desmaio e um tempo para ver antes de seguir
  async function faintPause(step) {
    const after = step.hp_after || {};
    const before = step.hp_before || {};
    const fainted = ['mine', 'opponent'].some((name) => after[name] === 0 && before[name] !== 0);
    if (fainted) {
      playFaintSound();
      await sleep(900);
    }
  }

  // finished(): Promise da última animação (o evolution.js espera ela acabar antes de mostrar a evolução)
  let lastPlay = Promise.resolve();
  window.BattleFx = {
    play: () => (lastPlay = play()),
    playTypeSound,
    finished: () => lastPlay,
  };
})();
