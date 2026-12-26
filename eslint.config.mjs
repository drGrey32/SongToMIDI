// The rules for the JavaScript of the window. Run: npx eslint .   (no other package is necessary)
const browser = ["window", "document", "location", "history", "localStorage", "navigator", "performance", "console", "fetch", "URL", "URLSearchParams", "Blob",
  "FormData", "Option", "Image", "Audio", "AudioContext", "OfflineAudioContext", "AudioBufferSourceNode", "Node", "Event", "CustomEvent", "KeyboardEvent", "AbortController", "DOMException", "MutationObserver",
  "ResizeObserver", "IntersectionObserver", "requestAnimationFrame", "cancelAnimationFrame", "requestIdleCallback", "getComputedStyle", "matchMedia",
  "setTimeout", "clearTimeout", "setInterval", "clearInterval", "queueMicrotask", "devicePixelRatio", "innerWidth", "innerHeight", "CSS", "HTMLElement"];
const node = ["require", "process", "__dirname"];

export default [
  { ignores: ["dist/", "**/vexflow/"] },
  {
    files: ["**/*.js", "**/*.cjs"],
    linterOptions: { reportUnusedDisableDirectives: "error" },
    languageOptions: { ecmaVersion: 2023, sourceType: "script", globals: Object.fromEntries([...browser, ...node].map((name) => [name, "readonly"])) },
    rules: Object.fromEntries(["array-callback-return", "constructor-super", "eqeqeq", "for-direction", "getter-return", "no-async-promise-executor",
      "no-case-declarations", "no-class-assign", "no-compare-neg-zero", "no-cond-assign", "no-const-assign", "no-constant-binary-expression",
      "no-constant-condition", "no-debugger", "no-dupe-args", "no-dupe-class-members", "no-dupe-else-if", "no-dupe-keys", "no-duplicate-case", "no-else-return",
      "no-empty", "no-empty-pattern", "no-eval", "no-ex-assign", "no-extra-boolean-cast", "no-fallthrough", "no-func-assign", "no-global-assign",
      "no-implied-eval", "no-inner-declarations", "no-invalid-regexp", "no-irregular-whitespace", "no-lonely-if", "no-loss-of-precision", "no-obj-calls",
      "no-prototype-builtins", "no-redeclare", "no-regex-spaces", "no-self-assign", "no-self-compare", "no-shadow", "no-shadow-restricted-names",
      "no-sparse-arrays", "no-undef", "no-unexpected-multiline", "no-unneeded-ternary", "no-unreachable",
      "no-unreachable-loop", "no-unsafe-finally", "no-unsafe-negation", "no-unsafe-optional-chaining", "no-unused-labels", "no-useless-assignment",
      "no-useless-backreference", "no-useless-catch", "no-useless-concat", "no-useless-escape", "no-useless-rename", "no-useless-return", "no-var",
      "no-with", "prefer-const", "use-isnan", "valid-typeof"].map((rule) => [rule, "error"]).concat([
      ["no-unused-vars", ["error", { args: "after-used", caughtErrors: "all", ignoreRestSiblings: true }]],
    ])),
  },
];
