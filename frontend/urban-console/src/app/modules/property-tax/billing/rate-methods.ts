/** The ways a city can value property, and where a rate table keeps each one's figures (as the server does). */
export type RateMethod = 'ARV' | 'UNIT_AREA' | 'CAPITAL_VALUE';

export const RATE_METHODS: Record<RateMethod, { values: string; rates: string; label: string; valueText: string; rateText: string }> = {
  ARV: { values: 'monthlyRentalValuePerSqft', rates: 'taxRatePercentOfArv', label: 'Annual rental value', valueText: 'monthly rental value, ₹ per sq ft', rateText: 'Tax on annual rental value' },
  UNIT_AREA: { values: 'unitAreaValuePerSqft', rates: 'taxRatePercentOfAnnualValue', label: 'Unit area value', valueText: 'value for a year, ₹ per sq ft', rateText: 'Tax on annual value' },
  CAPITAL_VALUE: { values: 'capitalValuePerSqft', rates: 'taxRatePercentOfCapitalValue', label: 'Capital value', valueText: 'capital value, ₹ per sq ft', rateText: 'Tax on capital value' },
};

export const LOCATION_METHODS = [
  { value: 'ROAD_CLASS', label: 'By the class of road' },
  { value: 'ROAD_WIDTH', label: 'By the width of the road in front' },
  { value: 'NONE', label: 'By the rate zone only' },
];

export function methodOf(rules: any): (typeof RATE_METHODS)[RateMethod] {
  return RATE_METHODS[(rules?.method as RateMethod) || 'ARV'] || RATE_METHODS.ARV;
}
