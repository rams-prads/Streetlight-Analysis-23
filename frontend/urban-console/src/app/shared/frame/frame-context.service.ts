import { Injectable, computed, effect, inject, signal } from '@angular/core';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { PtxI18nService } from '../../core/services/ptx-i18n.service';
import { WaterI18nService } from '../../core/services/water-i18n.service';
import { GrvI18nService } from '../../core/services/grv-i18n.service';
import { roleLabel } from '../../core/constants/role-labels';

export type PjTextSize = 'small' | 'normal' | 'large';

const TEXT_SIZE_KEY = 'pj_text_size';

/**
 * What the frame shows about the person and where they work (docs/PUROJAS_DESIGN_SYSTEM.md section 4): the state and city
 * by name from the sign-in reply (nothing hard-coded), the person's name and role in plain words, the screen language and
 * the text size. Also keeps <html lang> and <html data-text-size> in step, for screen readers and the rem-based sizes.
 */
@Injectable({ providedIn: 'root' })
export class FrameContextService {
  private auth = inject(KeycloakAuthService);
  private ptxI18n = inject(PtxI18nService);
  private waterI18n = inject(WaterI18nService);
  private grvI18n = inject(GrvI18nService);

  readonly isSuperAdmin = this.auth.isSuperAdmin;
  readonly isCitizen = computed(() => {
    const p = this.auth.userProfile();
    const roles = p?.roles || [];
    return p?.role === 'citizen' && roles.every((r) => r === 'citizen');
  });

  /** "Telangana". Kept for the tab, as it is only in the sign-in reply. */
  readonly stateName = computed(() => {
    const auth = this.auth;
    const city = auth.activeSubTenant();
    const state = auth.accessibleTenants().find((st) => st.stateCode === auth.activeTenant() || st.ulbs.some((u) => u.code === city));
    let name = state?.stateName || (auth.activeTenantName() && auth.activeTenantName() !== auth.activeTenant() ? auth.activeTenantName() : '');
    try {
      if (name) sessionStorage.setItem('urban_state_name', name);
      else name = sessionStorage.getItem('urban_state_name') || '';
    } catch {
      /* storage blocked: the strip shows the city alone */
    }
    return name;
  });

  /** "Greater Warangal Municipal Corporation", not "GWMC". */
  readonly cityName = computed(() => {
    const auth = this.auth;
    const code = auth.activeSubTenant();
    if (auth.activeSubTenantName() && auth.activeSubTenantName() !== 'Statewide Directorate') return auth.activeSubTenantName();
    for (const st of auth.accessibleTenants()) {
      const ulb = st.ulbs.find((u) => u.code === code);
      if (ulb) return ulb.name;
    }
    return auth.availableTenants().find((t) => t.tenantId === code)?.name || auth.activeTenantName() || code || '';
  });

  /** The city's short name for phones: its code ("GWMC"), else the full name. */
  readonly cityShort = computed(() => this.auth.activeSubTenant() || this.cityName());

  /** The person's name without the job title some accounts carry in brackets: "K. Srinivas (Water Section Officer)" -> "K. Srinivas". */
  readonly displayName = computed(() => {
    const p: any = this.auth.userProfile();
    const raw = String(p?.name || p?.fullName || p?.username || '').replace(/\s*\(.*\)\s*$/, '').trim();
    return raw || 'Signed in';
  });

  /** Two letters for the account menu. */
  readonly initials = computed(() => {
    const words = this.displayName().replace(/[^\p{L}\s]/gu, ' ').split(/\s+/).filter(Boolean);
    return ((words[0]?.[0] || '') + (words.length > 1 ? words[words.length - 1][0] : '')).toUpperCase() || '·';
  });

  /** "Water section officer", not "water_officer". */
  readonly roleText = computed(() => (this.isSuperAdmin() ? 'Platform administrator' : roleLabel(this.auth.userProfile()?.role)));

  /** The language of the service on screen; the strip's switch changes every service to match. */
  readonly language = computed<'en' | 'te'>(() => {
    const code = this.auth.activeModule().code;
    return code === 'WTR' ? this.waterI18n.lang() : code === 'GRV' ? this.grvI18n.lang() : this.ptxI18n.lang();
  });

  readonly textSize = signal<PjTextSize>(FrameContextService.storedSize());

  constructor() {
    effect(() => {
      const size = this.textSize();
      const root = document.documentElement;
      if (size === 'normal') delete root.dataset['textSize'];
      else root.dataset['textSize'] = size;
    });
    effect(() => {
      document.documentElement.lang = this.language() === 'te' ? 'te' : 'en';
    });
  }

  toggleLanguage(): void {
    const next = this.language() === 'te' ? 'en' : 'te';
    if (this.ptxI18n.lang() !== next) this.ptxI18n.toggle();
    if (this.waterI18n.lang() !== next) this.waterI18n.toggle();
    if (this.grvI18n.lang() !== next) this.grvI18n.toggle();
  }

  setTextSize(size: PjTextSize): void {
    this.textSize.set(size);
    try {
      if (size === 'normal') localStorage.removeItem(TEXT_SIZE_KEY);
      else localStorage.setItem(TEXT_SIZE_KEY, size);
    } catch {
      /* storage blocked: the size lasts for this visit */
    }
  }

  private static storedSize(): PjTextSize {
    try {
      const v = localStorage.getItem(TEXT_SIZE_KEY);
      return v === 'small' || v === 'large' ? v : 'normal';
    } catch {
      return 'normal';
    }
  }
}
