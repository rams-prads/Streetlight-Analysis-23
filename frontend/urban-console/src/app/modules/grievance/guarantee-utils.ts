import { GrvGuaranteeCase } from '../../core/models/grv.model';
import { PjTone } from '../../shared/ui';

/** Where a complaint past the law's limit stands. */
export function guaranteeTag(c: Pick<GrvGuaranteeCase, 'status'>): { tone: PjTone; text: string } {
  switch (c.status) {
    case 'RUNNING': return { tone: 'problem', text: 'Still open' };
    case 'TO_DECIDE': return { tone: 'pending', text: 'To decide' };
    case 'IMPOSED': return { tone: 'done', text: 'Imposed' };
    case 'WAIVED': return { tone: 'neutral', text: 'Waived' };
    default: return { tone: 'neutral', text: 'Joined to another' };
  }
}
