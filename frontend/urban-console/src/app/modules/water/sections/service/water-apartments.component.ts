import { Component, computed, inject, input, signal, viewChild } from '@angular/core';
import { WaterAccess } from '../../../../core/models/water.model';
import { BulkSummary } from '../../../../core/models/water-service.model';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact, plural } from '../../../../shared/format/pj-format';
import { RegisterSpec, WorkRegisterComponent } from '../../../../shared/register';
import { SPLIT_WORDS, buildingAsk } from '../../dialogs/service/building-ask';
import { WaterBuildingDrawerComponent } from '../../dialogs/service/water-building-drawer.component';

/** Buildings on one bulk connection, and the homes in each. */
@Component({
  selector: 'app-water-apartments',
  standalone: true,
  imports: [WaterBuildingDrawerComponent, WorkRegisterComponent],
  template: `
    <pj-work-register [spec]="spec()" [api]="water" (saved)="$event?.consumerNo && opened.set($event.consumerNo)" />
    @if (opened(); as no) { <app-water-building-drawer [consumerNo]="no" [permissions]="access().permissions" (closed)="opened.set('')" (changed)="register().list.load()" /> }
  `,
})
export class WaterApartmentsComponent {
  readonly access = input.required<WaterAccess>();
  readonly water = inject(WaterService);
  readonly opened = signal('');
  readonly register = viewChild.required(WorkRegisterComponent);
  readonly spec = computed<RegisterSpec<BulkSummary>>(() => ({
    path: '/bulk', label: 'Apartment buildings', one: 'building', many: 'buildings', placeholder: 'Building, association or consumer number', icon: 'ri-building-2-line',
    emptyHeading: 'No buildings yet', emptyText: 'Register a building that has one bulk connection, then add its homes.', id: (x) => x.consumerNo, title: (x) => x.association || x.consumerNo,
    tag: (x) => (x.status === 'ACTIVE' ? { tone: 'done', text: 'Supply on' } : { tone: 'problem', text: 'Supply off' }),
    columns: [{ head: 'Association', text: (x) => x.association || 'Not named yet', note: (x) => x.consumerNo }, { head: 'Address', text: (x) => x.address, from: 'md' }, { head: 'Bill goes to', text: (x) => (x.billTo === 'UNITS' ? 'Each home' : 'The association'), note: (x) => (x.billTo === 'UNITS' ? SPLIT_WORDS[x.splitBy] : '') },
      { head: 'Homes', num: true, text: (x) => plural(x.units, 'home') }, { head: 'Owed', num: true, text: (x) => moneyExact(x.due), from: 'lg' }],
    facts: () => [], opens: (x) => this.opened.set(x.consumerNo),
    add: this.access().permissions.includes('connection.edit') ? [{ text: 'Register a building', ask: () => buildingAsk(null) }] : [],
  }));
}
