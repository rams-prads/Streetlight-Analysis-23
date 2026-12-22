/** What someone already typed to the assistant, carried to the complaint form so they need not type it again. Kept until read. */
export interface ReportDraft {
  description: string;
  categoryCode: string;
}

let waiting: ReportDraft | null = null;

export function keepDraft(d: ReportDraft): void {
  waiting = d;
}

export function takeDraft(): ReportDraft | null {
  const d = waiting;
  waiting = null;
  return d;
}
