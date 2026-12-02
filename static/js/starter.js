/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
/*
 * Tela do pokémon inicial: mostra o nome do escolhido na caixa de confirmação
 * e só libera o botão depois de escolher. Sem JS a tela continua funcionando
 * (o servidor avisa se ninguém foi escolhido).
 * Usa delegação no document, então funciona também quando o site.js troca de página sem recarregar.
 */
(() => {
  const TYPE_LABELS = { grass: 'planta', fire: 'fogo', water: 'água' };

  function setup() {
    const form = document.querySelector('[data-starter-form]');
    if (!form) return;
    const checked = form.querySelector('input[name="especie"]:checked');
    update(form, checked);
  }

  function update(form, input) {
    const summary = form.querySelector('[data-starter-summary]');
    const button = form.querySelector('[data-starter-submit]');
    if (!input) {
      button.disabled = true;
      return;
    }
    const name = input.dataset.starterName;
    const type = TYPE_LABELS[input.dataset.starterType] || input.dataset.starterType;
    summary.textContent = `${name}, o pokémon de ${type}. É esse mesmo?`;
    button.textContent = `Escolher ${name}`;
    button.disabled = false;
  }

  document.addEventListener('change', (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.name !== 'especie') return;
    const form = input.closest('[data-starter-form]');
    if (form) update(form, input);
  });

  document.addEventListener('DOMContentLoaded', setup);
  document.addEventListener('site:navigated', setup);
  if (document.readyState !== 'loading') setup();
})();
