import { Component, ElementRef, EventEmitter, HostListener, Output, ViewChild, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { AppSwitcherComponent } from '../components/app-switcher/app-switcher.component';
import { IconComponent } from '../components/icon/icon.component';
import { FrameContextService } from './frame-context.service';
import { GlobalSearchComponent } from './global-search.component';

/**
 * The top bar (spec 4.2), the same for every role: the menu button (below 1024px), PUROJAS, the service switcher, search
 * and the account menu. The tenancy level is a tooltip on the brand, never a visible pill (AGENTS.md 3.2).
 */
@Component({
  selector: 'pj-top-bar',
  standalone: true,
  imports: [AppSwitcherComponent, IconComponent, GlobalSearchComponent],
  host: { class: 'pj-bar no-print' },
  template: `
    <button type="button" class="pj-frame-btn pj-bar-menu" (click)="menu.emit()" aria-label="Open the menu" title="Menu">
      <app-icon name="ri-menu-line" [size]="24"></app-icon>
    </button>

    <a class="pj-brand" href="/" (click)="goHome($event)" [attr.data-tooltip]="tenancy()" [title]="tenancy()" aria-label="PUROJAS home">
      <span class="pj-brand-mark" aria-hidden="true">P</span>
      <span class="pj-brand-name" aria-hidden="true">PUROJAS</span>
    </a>

    <span class="pj-bar-divider" aria-hidden="true"></span>
    <app-switcher class="pj-bar-switcher" variant="pill"></app-switcher>
    <span class="pj-bar-grow"></span>

    @if (!ctx.isCitizen()) { <pj-global-search></pj-global-search> }

    <div class="pj-account">
      <button #accountBtn type="button" class="pj-frame-btn pj-account-btn" (click)="accountOpen.set(!accountOpen())"
        [attr.aria-expanded]="accountOpen()" [attr.aria-label]="'Your account: ' + ctx.displayName()">
        <span class="pj-initials" aria-hidden="true">{{ ctx.initials() }}</span>
        <span class="pj-account-text">
          <span class="pj-account-name">{{ ctx.displayName() }}</span>
          <span class="pj-account-role">{{ ctx.roleText() }}</span>
        </span>
        <app-icon class="pj-account-chevron" name="ri-arrow-down-s-line" [size]="20"></app-icon>
      </button>

      @if (accountOpen()) {
        <div class="pj-click-away" (click)="accountOpen.set(false)"></div>
        <div class="pj-account-menu" role="region" aria-label="Your account">
          <div class="pj-account-head">
            <span class="pj-initials lg" aria-hidden="true">{{ ctx.initials() }}</span>
            <div class="pj-account-who">
              <strong>{{ ctx.displayName() }}</strong>
              @if (auth.userProfile()?.email) { <span>{{ auth.userProfile()?.email }}</span> }
            </div>
          </div>
          <dl class="pj-account-facts">
            <div><dt>Role</dt><dd>{{ ctx.roleText() }}</dd></div>
            @if (!ctx.isSuperAdmin() && ctx.cityName()) { <div><dt>Working in</dt><dd>{{ ctx.cityName() }}</dd></div> }
            @if (!ctx.isSuperAdmin()) { <div><dt>Service</dt><dd>{{ auth.activeModule().name }}</dd></div> }
          </dl>
          <button type="button" class="pj-frame-btn pj-account-signout" (click)="signOut()">
            <app-icon name="ri-logout-box-r-line" [size]="20"></app-icon> Sign out
          </button>
        </div>
      }
    </div>
  `,
})
export class TopBarComponent {
  /** The menu button: opens the sidebar drawer of whichever workspace is on screen. */
  @Output() menu = new EventEmitter<void>();
  @ViewChild('accountBtn') accountBtn?: ElementRef<HTMLButtonElement>;

  auth = inject(KeycloakAuthService);
  ctx = inject(FrameContextService);
  private router = inject(Router);

  accountOpen = signal(false);

  tenancy(): string {
    if (this.ctx.isSuperAdmin()) return 'Level 0 — Platform administration';
    return this.auth.activeSubTenant() ? 'Level 2 — City / ULB municipal body' : 'Level 1 — State';
  }

  /** The brand goes home: the Super Admin console, or the person's own service (the dashboard route sends them there). */
  goHome(event: Event): void {
    event.preventDefault();
    this.router.navigate([this.ctx.isSuperAdmin() ? '/admin' : '/dashboard']);
  }

  signOut(): void {
    this.accountOpen.set(false);
    this.auth.logout();
    this.router.navigate(['/login']);
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.accountOpen()) return;
    this.accountOpen.set(false);
    this.accountBtn?.nativeElement.focus();
  }
}
