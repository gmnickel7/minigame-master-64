// JavaScript lint rules.  JS here runs inside Project64's debugger
// (Debugger > Scripts, an ES5 engine), which provides its own globals.
//
// pre-commit installs ESLint and its plugins outside this folder, so load
// them from next to the running ESLint when they are not installed here.
const fs = require("fs");
const { createRequire } = require("module");

function load(name) {
  try {
    return require(name);
  } catch {
    return createRequire(fs.realpathSync(process.argv[1]))(name);
  }
}

const js = load("@eslint/js");
const globals = load("globals");

module.exports = [
  js.configs.recommended,
  {
    files: ["**/*.js"],
    languageOptions: {
      ecmaVersion: 5,
      sourceType: "script",
      globals: {
        ...globals.es5,
        // Project64 3.x script API
        events: "readonly",
        mem: "readonly",
        gpr: "readonly",
        cpu: "readonly",
        cop0: "readonly",
        fpr: "readonly",
        fs: "readonly",
        debug: "readonly",
        asm: "readonly",
        console: "readonly",
        screen: "readonly",
        pj64: "readonly",
        script: "readonly",
        exec: "readonly",
        alert: "readonly",
        AddressRange: "readonly",
        N64Image: "readonly",
        Socket: "readonly",
        Server: "readonly",
      },
    },
  },
  {
    files: ["eslint.config.cjs"],
    languageOptions: { ecmaVersion: 2022, sourceType: "commonjs", globals: globals.node },
  },
];
