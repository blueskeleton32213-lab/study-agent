// 코드 검사기(tools/check.py)가 쓰는 ESLint 설정. 직접 고칠 일은 거의 없고, 기준값은 tools/check_rules.json에서.
// 화면 JS는 일반 <script> 여러 개가 전역을 함께 쓰므로, 파일마다 "다른 파일이 선언한 이름"을 전역으로 알려 준다.
// 그래야 no-undef가 진짜로 정의 안 된 이름(오타·지워진 함수)만 잡는다.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import globals from "globals";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const JS_DIR = path.join(ROOT, "tools", "static", "js");
const R = JSON.parse(fs.readFileSync(path.join(ROOT, "tools", "check_rules.json"), "utf8"));

// 맨 왼쪽(들여쓰기 없음)에서 선언한 이름 = 그 파일의 전역
function topDecls(file) {
  const names = [];
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    let m = line.match(/^(?:async\s+)?function\s*\*?\s*([\w$]+)/) || line.match(/^class\s+([\w$]+)/)
      || line.match(/^(?:const|let|var)\s+([\w$]+)/);
    if (m) { names.push(m[1]); continue; }
    m = line.match(/^(?:const|let|var)\s+[{[]([^}\]]*)[}\]]/);
    if (m) for (const p of m[1].split(",")) { const n = p.split(":").pop().split("=")[0].trim(); if (/^[\w$]+$/.test(n)) names.push(n); }
  }
  return names;
}
const files = fs.existsSync(JS_DIR) ? fs.readdirSync(JS_DIR).filter(f => f.endsWith(".js")) : [];
const own = Object.fromEntries(files.map(f => [f, topDecls(path.join(JS_DIR, f))]));
const others = f => Object.fromEntries(files.filter(g => g !== f).flatMap(g => own[g]).filter(n => !own[f].includes(n)).map(n => [n, "writable"]));
const vendor = Object.fromEntries(R.js_vendor_globals.map(n => [n, "readonly"]));

// 코드에 적어 둔 작은 목록을 도는 for…of([…])는 반복이라기보다 몇 줄을 줄여 쓴 것이라 뺀다
const LOOP = ":matches(ForStatement, ForOfStatement:not([right.type='ArrayExpression']), ForInStatement, WhileStatement, DoWhileStatement)";
const inLoop = (sel, msg) => ({ selector: `${LOOP} > :matches(BlockStatement, ExpressionStatement) ${sel}`, message: msg });

export default [
  {
    files: ["tools/static/js/*.js"],
    languageOptions: { ecmaVersion: "latest", sourceType: "script", globals: { ...globals.browser, ...vendor } },
    linterOptions: { reportUnusedDisableDirectives: "off" },
    rules: {
      // 충돌·버그
      "no-undef": "error",
      "no-redeclare": ["error", { builtinGlobals: false }],
      "no-dupe-keys": "error", "no-dupe-args": "error", "no-dupe-else-if": "error", "no-duplicate-case": "error",
      "no-unreachable": "error", "no-self-assign": "error", "no-cond-assign": "error", "use-isnan": "error",
      "valid-typeof": "error", "no-unsafe-finally": "error", "no-unsafe-negation": "error", "no-func-assign": "error",
      "no-const-assign": "error", "getter-return": "error", "no-setter-return": "error", "no-loss-of-precision": "error",
      "no-compare-neg-zero": "error", "no-async-promise-executor": "warn", "no-fallthrough": "warn",
      "no-constant-condition": ["warn", { checkLoops: false }], "no-unused-vars": ["warn", { vars: "local", args: "none", caughtErrors: "none" }],
      // 효율
      "no-await-in-loop": "warn",
      "no-restricted-syntax": ["warn",
        inLoop("CallExpression[callee.name='$']", "반복문 안에서 $()로 DOM 검색 — 반복 밖에서 한 번 찾아 두기"),
        // 문서 전체 검색만 (element.querySelector처럼 방금 만든 요소 안을 찾는 건 범위가 작아 괜찮음)
        inLoop("CallExpression[callee.object.name='document'][callee.property.name=/^(querySelector|querySelectorAll|getElementById)$/]", "반복문 안에서 문서 전체 DOM 검색 — 반복 밖에서 한 번 찾아 두기"),
        inLoop("CallExpression[callee.property.name='getComputedStyle'], CallExpression[callee.name='getComputedStyle']", "반복문 안에서 getComputedStyle — 레이아웃 계산이 반복됨"),
        inLoop("CallExpression[callee.object.name='JSON'][callee.property.name=/^(parse|stringify)$/]", "반복문 안에서 JSON 변환 — 한 번만 하기"),
      ],
      // 가독성
      "complexity": ["warn", R.complexity],
      "max-depth": ["warn", R.max_depth],
      "max-lines-per-function": ["warn", { max: R.func_lines, skipBlankLines: true, skipComments: true, IIFEs: true }],
      "max-params": ["warn", R.max_params],
      "max-nested-callbacks": ["warn", R.max_nested_callbacks],
    },
  },
  ...files.map(f => ({ files: [`tools/static/js/${f}`], languageOptions: { globals: others(f) } })),
];
