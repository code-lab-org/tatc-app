// Rules for the JavaScript of the web app, which needs no packages of its own:
// run a pinned version of ESLint with npx (see the README).

const readonly = (...names) =>
  Object.fromEntries(names.map((name) => [name, "readonly"]));

export default [
  {
    files: ["src/tatc_app/static/**/*.js"],
    linterOptions: { reportUnusedDisableDirectives: "error" },
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: {
        // libraries that index.html loads
        ...readonly("$", "_", "Cesium"),
        // the browser
        ...readonly(
          "Blob", "URL", "alert", "confirm", "console", "document", "location",
          "navigator", "performance", "prompt", "setTimeout", "window",
        ),
      },
    },
    rules: Object.fromEntries(
      [
        "array-callback-return",
        "constructor-super",
        "for-direction",
        "getter-return",
        "no-async-promise-executor",
        "no-case-declarations",
        "no-compare-neg-zero",
        "no-cond-assign",
        "no-const-assign",
        "no-constant-binary-expression",
        "no-constant-condition",
        "no-dupe-args",
        "no-dupe-else-if",
        "no-dupe-keys",
        "no-duplicate-case",
        "no-duplicate-imports",
        "no-empty",
        "no-empty-pattern",
        "no-ex-assign",
        "no-fallthrough",
        "no-func-assign",
        "no-import-assign",
        "no-loss-of-precision",
        "no-prototype-builtins",
        "no-redeclare",
        "no-self-assign",
        "no-self-compare",
        "no-shadow-restricted-names",
        "no-sparse-arrays",
        "no-this-before-super",
        "no-undef",
        "no-unreachable",
        "no-unsafe-finally",
        "no-unsafe-negation",
        "no-unsafe-optional-chaining",
        "no-unused-vars",
        "no-useless-escape",
        "no-var",
        "prefer-const",
        "use-isnan",
        "valid-typeof",
      ].map((rule) => [rule, "error"]),
    ),
  },
];
