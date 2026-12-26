/// <reference types="vite/client" />

declare module '*.module.css' {
  const classes: Record<string, string>;
  export default classes;
}

/** Set by scripts/operatorDetails.ts through Vite's `define`; absent under vitest. */
declare const __OPERATOR_DETAILS__: import('./lib/operatorDetails').OperatorDetails | undefined;
