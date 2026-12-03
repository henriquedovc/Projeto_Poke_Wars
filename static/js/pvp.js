/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
/*
 * PvP sem WebSocket: a página pergunta ao servidor, a cada POLL_MS, se algo mudou.
 *
 * - Tela da batalha PvP e lobby têm um elemento com data-pvp-poll="<url do JSON>" e
 *   data-pvp-version="<versão atual>". Quando o JSON devolve outra versão (o oponente jogou,
 *   chegou um desafio...), a tela é recarregada pela navegação parcial do site.js (PokeNav).
 * - No lobby, se o JSON trouxer battle_url (o desafio foi aceito), vai direto para a batalha.
 * - data-pvp-deadline = segundos que faltam no turno; [data-pvp-clock] mostra a contagem.
 *   Quando chega a 0 a tela recarrega uma vez (para aparecer o botão de W.O., se couber).
 * - O servidor decide tudo: este arquivo só atualiza a tela.
 */
(function () {
  'use strict';

  const POLL_MS = 3000;
  let pollTimer = null;
  let clockTimer = null;

  function reload(url) {
    // url = outra página (lobby -> batalha): entra no histórico; sem url = recarrega a mesma
    if (window.PokeNav) window.PokeNav.navigate(url || window.location.href, Boolean(url));
    else window.location.assign(url || window.location.href);
  }

  function formatSeconds(total) {
    const minutes = Math.floor(total / 60);
    const seconds = String(total % 60).padStart(2, '0');
    return `${minutes}:${seconds}`;
  }

  function stop() {
    if (pollTimer) window.clearInterval(pollTimer);
    if (clockTimer) window.clearInterval(clockTimer);
    pollTimer = clockTimer = null;
  }

  function setup() {
    stop();
    const element = document.querySelector('[data-pvp-poll]');
    if (!element) return;
    const url = element.dataset.pvpPoll;
    const version = element.dataset.pvpVersion;

    const clock = document.querySelector('[data-pvp-clock]');
    let seconds = Number.parseInt(element.dataset.pvpDeadline || '0', 10);
    if (clock && seconds > 0) {
      clock.textContent = formatSeconds(seconds);
      clockTimer = window.setInterval(() => {
        seconds = Math.max(0, seconds - 1);
        clock.textContent = formatSeconds(seconds);
        if (seconds === 0) {
          window.clearInterval(clockTimer);
          clockTimer = null;
          if (element.dataset.pvpReloadOnTimeout === 'true') reload();
        }
      }, 1000);
    }

    let busy = false;
    pollTimer = window.setInterval(async () => {
      if (busy || document.hidden) return;   // aba escondida: não fica perguntando à toa
      busy = true;
      try {
        const response = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
        if (!response.ok) return;
        const state = await response.json();
        if (state.battle_url) {
          stop();
          reload(state.battle_url);
        } else if (state.version !== version) {
          stop();
          reload();
        }
      } catch (error) {
        // sem rede por um instante: tenta de novo no próximo intervalo
      } finally {
        busy = false;
      }
    }, POLL_MS);
  }

  // DESISTIR pede confirmação. Fase de captura (true): roda antes do envio pela navegação do site.js.
  document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.matches('[data-pvp-forfeit]')) return;
    if (!window.confirm('Desistir do duelo? O oponente vence (e leva a aposta).')) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  setup();
  document.addEventListener('site:navigated', setup);
})();
