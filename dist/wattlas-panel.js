// Wattlas' sidepaneler ("Wattlas" og "Wattlas Styring"): viser app-kortet i integrationens eget panel – ingen dashboards i brugerens YAML.
// Registreres af integrationen (__init__._kort → panel_custom); kortet selv indlæses af integrationen (add_extra_js_url).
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
      + '.indhold{padding:8px;max-width:1400px;margin:0 auto}</style><div class="top"></div><div class="indhold"></div>';
    // menuknappen åbner sidebjælken på telefonen (som i HA's egne paneler)
    await customElements.whenDefined('ha-menu-button').catch(() => {});
    if (customElements.get('ha-menu-button')) {
      this._menu = document.createElement('ha-menu-button');
      this._menu.hass = this._hass; this._menu.narrow = this._narrow;
      rod.querySelector('.top').appendChild(this._menu);
    }
    await customElements.whenDefined('energi-app-card');
    const kort = document.createElement('energi-app-card');
    kort.setConfig((this._panel.config && this._panel.config.kort) || {});
    kort.hass = this._hass;
    rod.querySelector('.indhold').appendChild(kort);
    this._kort = kort;
  }
}
if (!customElements.get('wattlas-panel')) customElements.define('wattlas-panel', WattlasPanel);
