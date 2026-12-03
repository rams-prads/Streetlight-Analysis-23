import { Injectable, signal } from '@angular/core';

export type GrvLang = 'en' | 'te';

const LANG_KEY = 'urban_grv_lang';

/**
 * Telugu / English for Module 3. Screens pass both words to L(en, te) where they say something, so each sentence and its
 * translation sit together; the choice is remembered on this device, like Property Tax's and Water's.
 */
@Injectable({ providedIn: 'root' })
export class GrvI18nService {
  readonly lang = signal<GrvLang>(this.saved());

  private saved(): GrvLang {
    try {
      return localStorage.getItem(LANG_KEY) === 'te' ? 'te' : 'en';
    } catch {
      return 'en';
    }
  }

  toggle(): void {
    const next: GrvLang = this.lang() === 'en' ? 'te' : 'en';
    this.lang.set(next);
    try {
      localStorage.setItem(LANG_KEY, next);
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }

  /** The words in the language on screen; English when there is no Telugu. */
  L(en: string, te?: string | null): string {
    return this.lang() === 'te' && te ? te : en;
  }

  /** A record's name in the language on screen, e.g. a category's nameEn / nameTe. */
  name(x: { nameEn: string; nameTe?: string | null } | null | undefined): string {
    return x ? this.L(x.nameEn, x.nameTe) : '';
  }
}
