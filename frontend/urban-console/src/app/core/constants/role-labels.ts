/** Plain words for each role, for people rather than for the system ("Water section officer", not "WATER_OFFICER"). */
const ROLE_LABELS: { [role: string]: string } = {
  super_admin: 'Platform administrator',
  system_admin: 'System administrator',
  state_director: 'State director',
  commissioner: 'Commissioner',
  water_officer: 'Water section officer',
  revenue_officer: 'Revenue officer',
  revenue_inspector: 'Revenue inspector',
  bill_collector: 'Bill collector',
  cashier: 'Cashier',
  csc_operator: 'Meeseva / CSC operator',
  meter_reader: 'Meter reader',
  water_field_staff: 'Water field staff',
  town_planner: 'Town planner',
  engineering_officer: 'Engineering officer',
  grievance_officer: 'Grievance cell officer',
  additional_commissioner: 'Additional Commissioner',
  call_centre_agent: 'Call centre agent',
  health_officer: 'Health officer',
  sanitary_inspector: 'Sanitary inspector',
  assistant_engineer: 'Assistant engineer',
  accountant: 'Accountant',
  accounts_officer: 'Accounts officer',
  internal_auditor: 'Internal auditor',
  department_officer: 'Department officer',
  citizen: 'Citizen',
};

/** A role not listed above still reads as words: "field_supervisor" becomes "Field supervisor". */
export function roleLabel(role?: string | null): string {
  if (!role) return '';
  return ROLE_LABELS[role] || role.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}
