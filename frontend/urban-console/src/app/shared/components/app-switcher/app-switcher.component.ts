import { Component, ElementRef, HostListener, Input, ViewChild, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { KeycloakAuthService, MODULE_WORKSPACES, ModuleMetadata } from '../../../core/services/keycloak.service';
import { IconComponent } from '../icon/icon.component';

interface ModuleGroup {
  domain: string;
  modules: ModuleMetadata[];
}

/**
 * The service switcher. The trigger says which service you are in and opens a panel that lists, in plain words:
 * the services you can use (large tiles; the ones not built yet as "Coming soon"), and, folded away, the ones you
 * do not have, grouped by area. Nothing scrolls sideways: tiles wrap, and on a phone the panel fills the screen.
 *
 * variant "pill" is the labelled button in the staff and citizen top bar; "icon" is the compact button in the
 * Super Admin bar. Both open the same panel.
 */
@Component({
  selector: 'app-switcher',
  standalone: true,
  imports: [CommonModule, IconComponent],
  templateUrl: './app-switcher.component.html',
  styleUrl: './app-switcher.component.scss',
})
export class AppSwitcherComponent {
  @Input() variant: 'pill' | 'icon' = 'pill';
  @ViewChild('searchBox') searchBox?: ElementRef<HTMLInputElement>;

  authService = inject(KeycloakAuthService);
  private host = inject(ElementRef<HTMLElement>);

  isOpen = signal(false);
  search = signal('');
  showOthers = signal(false);

  active = computed(() => this.authService.activeModule());

  private visible = computed(() => {
    const q = this.search().trim().toLowerCase();
    const list = this.authService.userModules();
    if (!q) return list;
    return list.filter((m) =>
      [m.name, m.description, m.domain, m.code].some((v) => (v || '').toLowerCase().includes(q)),
    );
  });

  /** Services this person may use and that have screens today. */
  ready = computed(() => this.visible().filter((m) => this.canUse(m) && this.isBuilt(m)));
  /** Services this person may use that are not built yet. */
  comingSoon = computed(() => this.visible().filter((m) => this.canUse(m) && !this.isBuilt(m)));
  /** Services this person does not have, by area. */
  others = computed<ModuleGroup[]>(() => {
    const groups = new Map<string, ModuleMetadata[]>();
    for (const m of this.visible().filter((x) => !this.canUse(x))) {
      groups.set(m.domain, [...(groups.get(m.domain) || []), m]);
    }
    return [...groups.entries()].map(([domain, modules]) => ({ domain, modules }));
  });
  othersCount = computed(() => this.others().reduce((n, g) => n + g.modules.length, 0));
  nothingFound = computed(() => !!this.search().trim() && !this.visible().length);

  canUse(m: ModuleMetadata): boolean {
    return !!(m.hasAccess ?? m.has_access) || this.authService.isSuperAdmin();
  }

  isBuilt(m: ModuleMetadata): boolean {
    return !!MODULE_WORKSPACES[m.code];
  }

  isCurrent(m: ModuleMetadata): boolean {
    return this.active().code === m.code;
  }

  toggle(): void {
    if (this.isOpen()) {
      this.close();
      return;
    }
    this.search.set('');
    this.showOthers.set(false);
    this.isOpen.set(true);
    setTimeout(() => this.searchBox?.nativeElement.focus(), 30);
  }

  close(): void {
    this.isOpen.set(false);
  }

  onSearch(value: string): void {
    this.search.set(value);
    // a search looks through everything, including the services you do not have
    if (value.trim()) this.showOthers.set(true);
  }

  choose(m: ModuleMetadata): void {
    if (!this.canUse(m) || !this.isBuilt(m)) return;
    if (this.authService.switchModule(m)) this.close();
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (this.isOpen()) this.close();
  }

  @HostListener('document:click', ['$event'])
  clickOut(event: MouseEvent): void {
    if (this.isOpen() && !(this.host.nativeElement as HTMLElement).contains(event.target as Node)) this.close();
  }
}
