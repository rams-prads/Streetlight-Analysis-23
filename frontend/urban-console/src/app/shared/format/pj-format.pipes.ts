import { Pipe, PipeTransform } from '@angular/core';
import {
  PjLang, PjMoneyStyle, dateText, duration, financialYear, kilolitres, money, monthText, percent, plural, timeText,
} from './pj-format';

/** Money in templates: {{ amount | pjMoney }} (whole rupees), {{ amount | pjMoney:'short' }}, {{ amount | pjMoney:'exact' }}. */
@Pipe({ name: 'pjMoney', standalone: true })
export class PjMoneyPipe implements PipeTransform {
  transform(amount: number | null | undefined, style: PjMoneyStyle = 'whole'): string {
    return money(amount, style);
  }
}

/** {{ 84.48 | pjPercent }} -> "84%". */
@Pipe({ name: 'pjPercent', standalone: true })
export class PjPercentPipe implements PipeTransform {
  transform(value: number | null | undefined): string {
    return percent(value);
  }
}

/** {{ hours | pjDuration }} -> "21 days". */
@Pipe({ name: 'pjDuration', standalone: true })
export class PjDurationPipe implements PipeTransform {
  transform(hours: number | null | undefined): string {
    return duration(hours);
  }
}

/** {{ value | pjKl }} -> "14.7 kL". */
@Pipe({ name: 'pjKl', standalone: true })
export class PjKilolitresPipe implements PipeTransform {
  transform(value: number | null | undefined): string {
    return kilolitres(value);
  }
}

/** {{ 5 | pjPlural:'bill' }} -> "5 bills". */
@Pipe({ name: 'pjPlural', standalone: true })
export class PjPluralPipe implements PipeTransform {
  transform(count: number, one: string, many?: string): string {
    return plural(count, one, many);
  }
}

/**
 * Dates: {{ d | pjDate }} -> "13 Dec 2026", {{ d | pjDate:'month' }} -> "Dec 2026", {{ d | pjDate:'time' }} -> "4:30 pm",
 * {{ d | pjDate:'fy' }} -> "2026–27". Pass the screen language second for Telugu month names.
 */
@Pipe({ name: 'pjDate', standalone: true })
export class PjDatePipe implements PipeTransform {
  transform(value: Date | string | number | null | undefined, kind: 'date' | 'month' | 'time' | 'fy' = 'date', lang: PjLang = 'en'): string {
    if (kind === 'month') return monthText(value, lang);
    if (kind === 'time') return timeText(value);
    if (kind === 'fy') return financialYear(value);
    return dateText(value, lang);
  }
}

/** Every formatting pipe, for a component's `imports`. */
export const PJ_FORMAT_PIPES = [PjMoneyPipe, PjPercentPipe, PjDurationPipe, PjKilolitresPipe, PjPluralPipe, PjDatePipe] as const;
