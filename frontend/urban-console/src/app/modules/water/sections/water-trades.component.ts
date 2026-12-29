import { Component, inject, input } from '@angular/core';
import { WaterAccess } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { plural } from '../../../shared/format/pj-format';
import { RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';

interface TradeOnHome { consumerNo: string; consumerName: string; address: string; wardNumber: number | null; upin: string; licenceNo: string; trade: string; category: string; areaSqft: number }

/** Licensed trades in buildings whose water is still billed as a home (TRL-FR-018). The officer changes the category through a connection's own application, or leaves it when the trade uses no water of its own. */
@Component({
  selector: 'app-water-trades',
  standalone: true,
  imports: [WorkRegisterComponent],
  template: `<pj-work-register [spec]="spec" [api]="water" />`,
})
export class WaterTradesComponent {
  readonly access = input.required<WaterAccess>();
  readonly water = inject(WaterService);
  readonly spec: RegisterSpec<TradeOnHome> = {
    path: '/trade-checks', label: 'Trades on home connections', one: 'connection to check', many: 'connections to check', placeholder: 'Consumer number, name, trade or property', icon: 'ri-store-2-line', exports: true,
    emptyHeading: 'Nothing to check', emptyText: 'Every licensed trade with water is billed as a trade.', id: (x) => `${x.consumerNo} ${x.licenceNo}`, title: (x) => x.trade, stateHead: 'Billed as', tag: () => ({ tone: 'pending', text: 'Home' }),
    columns: [{ head: 'Connection', text: (x) => x.consumerName, note: (x) => x.consumerNo, noteHead: 'Consumer number' }, { head: 'Trade there', text: (x) => x.trade, note: (x) => x.category, noteHead: 'Kind of trade' },
      { head: 'Address', from: 'md', text: (x) => x.address, note: (x) => (x.wardNumber ? `Ward ${x.wardNumber}` : ''), noteHead: 'Ward' }, { head: 'Area', num: true, from: 'lg', text: (x) => `${x.areaSqft.toLocaleString('en-IN')} sq ft` }],
    facts: (x) => [...fact('Connection', x.consumerNo, true), ...fact('Consumer', x.consumerName), ...fact('Address', x.address), ...fact('Property', x.upin, true), ...fact('Trade licence', x.licenceNo, true), ...fact('Kind of trade', x.category),
      ...fact('Area', plural(x.areaSqft, 'sq ft', 'sq ft')), ...fact('What to do', 'If the trade uses this water, open an application to change the category. If it does not, leave the connection as it is.')],
  };
}
