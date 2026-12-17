// Wattlas' sidepaneler ("Wattlas" og "Wattlas Styring"): viser app-kortet i integrationens eget panel – ingen dashboards i brugerens YAML.
// Registreres af integrationen (kerne._paneler → panel_custom). Panelet henter selv kortet i sin egen version: appen på telefonen kan stå med den
// gamle side (og det gamle kort) længe efter en opdatering, og så manglede nye faner. Derfor har navnene versionen i (ENDELSE).
const SOEG = new URL(import.meta.url).search, ENDELSE = SOEG.toLowerCase().replace(/[^a-z0-9]+/g, '-');
class WattlasPanel extends HTMLElement {
  set hass(h) { this._hass = h; if (this._kort) this._kort.hass = h; if (this._menu) this._menu.hass = h; this._lav(); }
  set narrow(n) { this._narrow = n; if (this._menu) this._menu.narrow = n; }
  set panel(p) { this._panel = p; this._lav(); }

  async _lav() {
    if (this._bygger || !this._hass || !this._panel) return;
    this._bygger = true;
    const rod = this.attachShadow({mode: 'open'});
    rod.innerHTML = '<style>:host{display:block;min-height:100vh;background:var(--primary-background-color)}'
      + '.top{display:flex;align-items:center;height:var(--header-height,56px);padding:0 4px;background:var(--app-header-background-color,var(--primary-color));color:var(--app-header-text-color,#fff)}'
      + '.titel{margin-left:12px;font-size:var(--app-header-title-font-size,20px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
      + '.indhold{padding:8px}</style><div class="top"><div class="titel"></div></div><div class="indhold"></div>';
    // titlen som i HA's egne sider (samme fulde bredde som 0.8.0's panel-visning)
    rod.querySelector('.titel').textContent = this._panel.title || 'Wattlas';
    // menuknappen åbner sidebjælken på telefonen (som i HA's egne paneler)
    await customElements.whenDefined('ha-menu-button').catch(() => {});
    if (customElements.get('ha-menu-button')) {
      this._menu = document.createElement('ha-menu-button');
      this._menu.hass = this._hass; this._menu.narrow = this._narrow;
      rod.querySelector('.top').prepend(this._menu);
    }
    try { await import('./energi-app-card.js' + SOEG); }
    catch (e) { console.error(e); rod.querySelector('.indhold').textContent = 'Wattlas kunne ikke hentes. Genindlæs siden.'; return; }
    const kort = document.createElement('energi-app-card' + ENDELSE);
    kort.setConfig((this._panel.config && this._panel.config.kort) || {});
    kort.hass = this._hass;
    rod.querySelector('.indhold').appendChild(kort);
    this._kort = kort;
  }
}
if (!customElements.get('wattlas-panel' + ENDELSE)) customElements.define('wattlas-panel' + ENDELSE, WattlasPanel);
