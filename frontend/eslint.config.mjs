import coreWebVitals from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

/**
 * ESLint-Konfiguration im Flat-Format.
 *
 * `eslint-config-next` ab Version 16 liefert die Konfiguration direkt als Flat-Config;
 * die frueher noetige Kompatibilitaetsschicht (`FlatCompat`) faellt damit weg und
 * wuerde beim Laden auch scheitern.
 */
export default [
  ...coreWebVitals,
  ...typescript,
  { ignores: [".next/**", "node_modules/**"] },
  {
    rules: {
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
    },
  },
];
