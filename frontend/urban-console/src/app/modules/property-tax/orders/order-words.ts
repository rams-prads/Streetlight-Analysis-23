import { Dispute, DisputeOutcome, ShowCause, ShowCauseOutcome, ShowCausePurpose } from '../../../core/models/ptx-more.model';
import { PtxTagText } from '../shared/ptx-list.component';

/** The kinds of show-cause notice, as an officer would say them. */
export const PURPOSES: { value: ShowCausePurpose; label: string }[] = [
  { value: 'RECOVERY', label: 'Before recovery action' },
  { value: 'BACK_ASSESSMENT', label: 'Tax for earlier years' },
  { value: 'UNDER_DECLARATION', label: 'Under-declared self-assessment' },
  { value: 'SETBACK_PENALTY', label: 'Setback shortfall' },
  { value: 'RAINWATER_PENALTY', label: 'No rainwater harvesting' },
];

export const SHOW_CAUSE_STEPS = [
  { value: 'OPEN', label: 'Not yet decided' },
  { value: 'DRAFT', label: 'To send' },
  { value: 'ISSUED', label: 'Waiting for a reply' },
  { value: 'REPLIED', label: 'Owner replied' },
  { value: 'HEARING', label: 'Hearing fixed' },
  { value: 'HEARD', label: 'To decide' },
  { value: 'DECIDED', label: 'Decided' },
  { value: 'CANCELLED', label: 'Withdrawn' },
];

export const OUTCOME_WORDS: Record<ShowCauseOutcome, string> = { CONFIRMED: 'Confirmed', REDUCED: 'Reduced', DROPPED: 'Dropped' };

export const DISPUTE_OUTCOMES: { value: DisputeOutcome; label: string }[] = [
  { value: 'ALLOWED', label: 'Allowed' },
  { value: 'PARTLY_ALLOWED', label: 'Partly allowed' },
  { value: 'REJECTED', label: 'Rejected' },
  { value: 'SETTLED', label: 'Settled' },
  { value: 'WITHDRAWN', label: 'Withdrawn' },
];

export function showCauseTag(s: Pick<ShowCause, 'status' | 'outcome'>): PtxTagText {
  if (s.status === 'DECIDED') return { tone: s.outcome === 'DROPPED' ? 'neutral' : 'done', text: OUTCOME_WORDS[s.outcome!] };
  if (s.status === 'CANCELLED') return { tone: 'neutral', text: 'Withdrawn' };
  if (s.status === 'DRAFT' || s.status === 'HEARD' || s.status === 'REPLIED') {
    return { tone: 'pending', text: SHOW_CAUSE_STEPS.find((x) => x.value === s.status)!.label };
  }
  return { tone: 'info', text: SHOW_CAUSE_STEPS.find((x) => x.value === s.status)!.label };
}

export function disputeTag(d: Pick<Dispute, 'status' | 'outcome' | 'stayActive'>): PtxTagText {
  if (d.status === 'CLOSED') return { tone: 'neutral', text: DISPUTE_OUTCOMES.find((o) => o.value === d.outcome)?.label || 'Closed' };
  return d.stayActive ? { tone: 'problem', text: 'Stayed' } : { tone: 'pending', text: 'Open' };
}
