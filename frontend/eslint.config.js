import js from '@eslint/js'
import globals from 'globals'
import react from 'eslint-plugin-react'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'

// no-restricted-syntax replaces rather than merges per file, so a file
// exempt from one selector re-lists the rest.
const RESTRICTED_SYNTAX = [
  {
    selector:
      'JSXOpeningElement[name.name="input"] > JSXAttribute[name.name="type"][value.value=/^(date|datetime-local|time)$/]',
    message:
      'Native date and time inputs are banned; use the shared DatePicker.',
  },
  {
    selector:
      "BinaryExpression[operator=/^[!=]==?$/]:has(MemberExpression[property.name='status']):has(Literal[raw=/^[1-5]\\d\\d$/])",
    message:
      'Compare HTTP statuses with StatusCodes.* from http-status-codes (api/client.ts does).',
  },
  {
    selector: "NewExpression[callee.name='Date'] > Literal[value=/^\\d{4}-\\d{2}-\\d{2}$/]",
    message:
      'new Date(\'YYYY-MM-DD\') parses as UTC midnight; use parseISODateLocal() from utils/calendar.ts.',
  },
  {
    selector:
      "CallExpression[callee.property.name=/^(slice|substring|replace)$/][callee.object.callee.name='formatMoney']",
    message:
      'Do not edit a formatted price; use formatMoney(cents, locale, { symbol: false }) (lib/organizerPromotions.ts).',
  },
]

const INTL_PER_CALL = {
  selector: ":function NewExpression[callee.object.name='Intl']",
  message:
    'An Intl constructor per call is slow in a list render; build it at module scope or use cachedDateTimeFormat() from utils/intlFormat.ts.',
}

const LINK_WITHOUT_LOCALE = {
  selector:
    "JSXAttribute[name.name='to'] > JSXExpressionContainer > :matches(MemberExpression[object.name='ROUTES'], CallExpression[callee.object.name='ROUTES'], TemplateLiteral[expressions.0.type='MemberExpression'][expressions.0.object.name='ROUTES'], TemplateLiteral[expressions.0.callee.object.name='ROUTES'])",
  message:
    'A bare ROUTES path drops the language prefix; wrap it in localePath() from hooks/useLocalePath.ts.',
};

const JS_EXTENSION_IN_CONSTANTS = {
  selector:
    ':matches(ImportDeclaration, ExportNamedDeclaration, ExportAllDeclaration)[source.value=/^\\.\\.?\\/(?!.*\\.js$)/]',
  message:
    'Import with a .js extension here; Pages Functions load the constants as unbundled ESM.',
}

export default tseslint.config(
  { ignores: ['dist', 'coverage', 'src/_generated'] },
  {
    extends: [
      js.configs.recommended,
      ...tseslint.configs.recommended,
      react.configs.flat.recommended,
      react.configs.flat['jsx-runtime'],
    ],
    files: ['**/*.{ts,tsx}'],
    linterOptions: { reportUnusedDisableDirectives: 'error' },
    languageOptions: {
      ecmaVersion: 2021,
      globals: globals.browser,
    },
    settings: {
      react: { version: '18.3' },
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': [
        'warn',
        { allowConstantExport: true },
      ],
      'react/prop-types': 'off',
      'react/no-array-index-key': 'error',
      quotes: ['error', 'single', { avoidEscape: true, allowTemplateLiterals: true }],
      'jsx-quotes': ['error', 'prefer-double'],
      'no-restricted-syntax': ['error', ...RESTRICTED_SYNTAX, INTL_PER_CALL, LINK_WITHOUT_LOCALE],
    },
  },
  {
    // Admin URLs have no language prefix.
    files: [
      'src/routes/Admin*/**',
      'src/components/Admin*/**',
      'src/components/Promotion{CapStrip,GrantForm,Requests,Trust,sTable}/**',
    ],
    rules: { 'no-restricted-syntax': ['error', ...RESTRICTED_SYNTAX, INTL_PER_CALL] },
  },
  {
    // The admin Promotions copy lives in constants/promotions.ts.
    files: ['src/routes/AdminPromotion*/**/*.tsx', 'src/components/Promotion*/**/*.tsx'],
    ignores: ['**/*.test.tsx'],
    rules: {
      'react/jsx-no-literals': [
        'error',
        { ignoreProps: true, allowedStrings: ['·', '—', '–', '↗', '✓', '“', '”', '#', '/', '+', '(', ')', ':'] },
      ],
    },
  },
  {
    // utils/intlFormat.ts holds the formatter caches, whose miss path builds the formatter.
    files: ['src/utils/intlFormat.ts'],
    rules: { 'no-restricted-syntax': ['error', ...RESTRICTED_SYNTAX] },
  },
  {
    files: ['src/constants/**/*.ts'],
    ignores: ['**/*.test.ts'],
    rules: { 'no-restricted-syntax': ['error', ...RESTRICTED_SYNTAX, INTL_PER_CALL, JS_EXTENSION_IN_CONSTANTS] },
  },
  {
    files: ['**/*.test.{ts,tsx}', 'src/test/**'],
    rules: {
      'react-refresh/only-export-components': 'off',
    },
  },
)
