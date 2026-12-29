import { Component, inject, input, output, viewChild } from '@angular/core';
import { TrlAccess, TrlPublication } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, timeText } from '../../../shared/format/pj-format';
import { RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { TrlToldComponent } from '../shared/trl-told.component';

/** Told to other departments (TRL-FR-018, 019): each time a licence is issued, changed or ended, Property Tax, Water, Fire NOC and User Charges are told, and this lists what each did and what still needs a person. */
@Component({
  selector: 'app-trl-shared',
  standalone: true,
  imports: [TrlToldComponent, WorkRegisterComponent],
  template: `
    <ng-template #more let-x><app-trl-told [of]="x" /></ng-template>
    <pj-work-register [spec]="spec" [api]="trl.forms" [more]="more" />
  `,
})
export class TrlSharedComponent {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  readonly trl = inject(TrlService);
  private register = viewChild.required(WorkRegisterComponent);

  readonly spec: RegisterSpec<TrlPublication> = {
    path: '/publications', label: 'Told to other departments', one: 'message', many: 'messages', placeholder: 'Trade or licence number', icon: 'ri-share-forward-line', groupKey: 'waiting', exports: true,
    emptyHeading: 'Nothing here', emptyText: 'Each licence issued, renewed, changed or closed is passed on by itself, and shows here.',
    id: (p) => p.id, title: (p) => p.name || p.licenceNo, tag: (p) => (p.waiting ? { tone: 'pending', text: 'Something to do' } : { tone: 'done', text: 'Passed on' }),
    groups: [{ value: '', text: 'All' }, { value: 'true', text: 'Something to do', count: (p) => p.waiting }],
    columns: [
      { head: 'Trade', text: (p) => p.name || '', note: (p) => p.licenceNo, noteHead: 'Licence' }, { head: 'What happened', text: (p) => p.whyText, note: (p) => `${dateText(p.at)}, ${timeText(p.at)}`, noteHead: 'When' },
      { head: 'What is left', from: 'md', text: (p) => p.results.filter((r) => r.state === 'WAIT').map((r) => `${r.moduleName}: ${r.text}`).join(' ') || 'Nothing' },
    ],
    facts: (p) => [...fact('Licence', p.licenceNo, true), ...fact('What happened', p.whyText), ...fact('When', `${dateText(p.at)}, ${timeText(p.at)}`)],
    actions: (p) => [
      ...(p.waiting && this.access().permissions.includes('publish.manage')
        ? [{ text: 'Tell them again', ask: () => ({ heading: `Tell the departments about ${p.name || p.licenceNo} again`, path: `/establishments/${encodeURIComponent(p.licenceNo)}/publish`, saveText: 'Tell them again', intro: 'Do this once the record it waits for has been put right.', fields: [] }) }] : []),
      { text: 'Open the trade', run: () => this.navigate.emit(`trades/${p.licenceNo}`) },
    ],
  };

  reload(): void {
    this.register().list.load();
  }
}
