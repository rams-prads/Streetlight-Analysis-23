import { Component, EventEmitter, OnInit, Output, inject, signal } from '@angular/core';
import { NavigationEnd, Router } from '@angular/router';
import { filter } from 'rxjs/operators';
import { IconComponent } from '../icon/icon.component';
import { SUPER_ADMIN_SECTIONS, SuperAdminMenuItem, SuperAdminSection } from '../../../core/models/super-admin.model';

/**
 * The Super Admin menu: the list part of the shared night-navy sidebar (src/styles/frame.scss). The frame around it (drawer
 * header, pin, version) is in app.html, as for every other role.
 */
@Component({
  selector: 'app-super-admin-sidebar',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-side-list', role: 'navigation', 'aria-label': 'Administration menu' },
  templateUrl: './super-admin-sidebar.component.html',
})
export class SuperAdminSidebarComponent implements OnInit {
  /** A page was chosen: the drawer closes on phones and tablets. */
  @Output() picked = new EventEmitter<void>();

  private router = inject(Router);

  readonly sections: SuperAdminSection[] = SUPER_ADMIN_SECTIONS;
  readonly activeItemId = signal<string>('TH-01');

  ngOnInit(): void {
    this.syncActiveItemFromUrl();
    this.router.events
      .pipe(filter((event): event is NavigationEnd => event instanceof NavigationEnd))
      .subscribe(() => this.syncActiveItemFromUrl());
  }

  private syncActiveItemFromUrl(): void {
    try {
      const item = this.router.parseUrl(this.router.url).queryParams['item'];
      if (item && this.activeItemId() !== item) this.activeItemId.set(item);
    } catch {
      // ignore URL parse errors
    }
  }

  selectItem(item: SuperAdminMenuItem): void {
    this.activeItemId.set(item.id);
    const parentSection = this.sections.find((s) => s.items.some((i) => i.id === item.id));
    this.router.navigate(['/admin'], { queryParams: { section: parentSection ? parentSection.id : 'tenancy', item: item.id } });
    this.picked.emit();
  }
}
