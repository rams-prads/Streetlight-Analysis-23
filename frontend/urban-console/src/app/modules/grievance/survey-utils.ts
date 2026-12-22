import { GrvSuggestionOutcome, GrvSurvey } from '../../core/models/grv.model';

type Tone = 'done' | 'info' | 'pending' | 'problem' | 'neutral';

export const OUTCOMES: { code: GrvSuggestionOutcome; en: string; te: string; tone: Tone }[] = [
  { code: 'ADOPTED', en: 'Taken up', te: 'స్వీకరించారు', tone: 'done' },
  { code: 'CONSIDERED', en: 'Being looked at', te: 'పరిశీలనలో ఉంది', tone: 'info' },
  { code: 'DECLINED', en: 'Not taken up', te: 'స్వీకరించలేదు', tone: 'neutral' },
];

export const SURVEY_STATES: Record<GrvSurvey['state'], { text: string; tone: Tone }> = {
  DRAFT: { text: 'Draft', tone: 'neutral' }, SCHEDULED: { text: 'Opens later', tone: 'pending' }, OPEN: { text: 'Open', tone: 'info' }, CLOSED: { text: 'Closed', tone: 'done' },
};

export const QUESTION_TYPES = [
  { code: 'FACES', text: 'Three faces (counts in the score)' }, { code: 'CHOICE', text: 'Choose one' }, { code: 'TEXT', text: 'In their own words' },
];

/** Why a survey cannot be sent yet, or nothing. */
export function unanswered(survey: Pick<GrvSurvey, 'questions'>, answers: Record<string, unknown>): string[] {
  return survey.questions.filter((q) => q.type !== 'TEXT' && (answers[q.id] === undefined || answers[q.id] === '')).map((q) => q.id);
}
