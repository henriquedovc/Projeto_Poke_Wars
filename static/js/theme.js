/* ⚠ Mudou este arquivo? Troque o valor de asset_v no começo de templates/base.html (senão o navegador usa a versão antiga do cache). */
// Botão claro/escuro do cabeçalho.
// O tema começa no visual claro (Retrô GBA). A escolha fica salva no localStorage
// e um script no <head> do base.html aplica ela antes da página aparecer
// (assim não pisca o tema errado). Aqui só tratamos o clique e o texto do botão.
(() => {
  // ⚠ Mesma chave e mesmas cores (#10151d escuro / #1f5f6e claro) do script no <head> do base.html: mude nos dois.
  const STORAGE_KEY = 'pokemon-battle-theme';
  const root = document.documentElement;

  function currentTheme() {
    return root.dataset.theme === 'dark' ? 'dark' : 'light';
  }

  function updateToggle() {
    const toggle = document.getElementById('theme-toggle');
    if (!toggle) return;
    const dark = currentTheme() === 'dark';
    const label = dark ? 'Mudar para o modo claro' : 'Mudar para o modo escuro';
    toggle.setAttribute('aria-pressed', String(dark));
    toggle.setAttribute('aria-label', label);
    toggle.title = label;
    // Logado, o botão está no menu de perfil e tem um texto visível (base.html, [data-theme-label])
    const text = toggle.querySelector('[data-theme-label]');
    if (text) text.textContent = dark ? 'Mudar para o claro' : 'Mudar para o escuro';
  }

  function applyTheme(theme) {
    if (theme === 'dark') root.dataset.theme = 'dark';
    else delete root.dataset.theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === 'dark' ? '#10151d' : '#1f5f6e';
    try { localStorage.setItem(STORAGE_KEY, theme); } catch {}
    updateToggle();
  }

  // Delegação: o cabeçalho é trocado na navegação parcial (site.js), então o
  // botão é recriado a cada página.
  document.addEventListener('click', (event) => {
    if (!(event.target instanceof Element)) return;
    if (!event.target.closest('#theme-toggle')) return;
    applyTheme(currentTheme() === 'dark' ? 'light' : 'dark');
  });

  document.addEventListener('site:navigated', updateToggle);
  updateToggle();
})();
