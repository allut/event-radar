/** Who runs Event Radar, as published on the legal pages. Null until supplied in
 * runtime config; the values never enter the repo. */
export interface OperatorDetails {
  /** The full registered name, legal form included. */
  name: string | null;
  registryCode: string | null;
  seat: string | null;
  vatNumber: string | null;
}

export const NO_OPERATOR_DETAILS: OperatorDetails = {
  name: null,
  registryCode: null,
  seat: null,
  vatNumber: null,
};

/** The details scripts/operatorDetails.ts put in the bundle when it was built.
 * Vitest runs without that step, so tests see none supplied. */
export const OPERATOR_DETAILS: OperatorDetails =
  typeof __OPERATOR_DETAILS__ === 'undefined' ? NO_OPERATOR_DETAILS : __OPERATOR_DETAILS__;
