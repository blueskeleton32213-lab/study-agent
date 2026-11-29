// 코드 검사기(tools/check.py)용: 화면 JS를 실제 파서(espree, ESLint에 들어 있음)로 읽어 구조 정보를 JSON으로 낸다.
//   decls       파일마다 맨 위에서 선언한 이름과 줄
//   loadRefs    로드할 때 바로 실행되는 코드(함수 본문 밖)에서 쓰는 이름과 줄 → 로드 순서 검사
//   globalKeys  document/window에 건 keydown 핸들러가 비교하는 키와 줄 → 단축키 충돌 검사
//   loopCalls   함수 경계를 넘지 않고 반복문 안에 있는 호출의 줄 → 「반복문 안 DOM 검색」 경고가 진짜인지 (반복문에서 만든 이벤트 핸들러 안은 빼려고)
// 사용: node tools/lint/js_facts.mjs <js 파일...>
import fs from "node:fs";
import path from "node:path";
import * as espree from "espree";

const FN = new Set(["FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"]);
const out = { decls: {}, loadRefs: [], globalKeys: [], loopCalls: [], parseErrors: [] };

function children(node) {
  const res = [];
  for (const [k, v] of Object.entries(node)) {
    if (k === "parent" || !v || typeof v !== "object") continue;
    if (Array.isArray(v)) v.forEach(x => x && typeof x.type === "string" && res.push([k, x]));
    else if (typeof v.type === "string") res.push([k, v]);
  }
  return res;
}

// 이름 "사용"만 (선언하는 자리·속성 이름은 뺀다)
function refs(node, file, parentKey = "", parent = null) {
  if (FN.has(node.type)) return;  // 함수 본문은 부를 때 실행 → 로드 시점 아님
  if (node.type === "ClassBody") return;
  if (node.type === "Identifier") {
    const skip = (parent?.type === "MemberExpression" && parentKey === "property" && !parent.computed)
      || ((parent?.type === "Property" || parent?.type === "MethodDefinition" || parent?.type === "PropertyDefinition") && parentKey === "key" && !parent.computed)
      || (parent?.type === "VariableDeclarator" && parentKey === "id")
      || parent?.type === "LabeledStatement" || parent?.type === "BreakStatement" || parent?.type === "ContinueStatement";
    if (!skip) out.loadRefs.push({ file, line: node.loc.start.line, name: node.name });
    return;
  }
  for (const [k, c] of children(node)) refs(c, file, k, node);
}

function declNames(node, add) {
  if (!node) return;
  if (node.type === "Identifier") add(node.name, node.loc.start.line);
  else if (node.type === "ObjectPattern") node.properties.forEach(p => declNames(p.type === "RestElement" ? p.argument : p.value, add));
  else if (node.type === "ArrayPattern") node.elements.forEach(e => declNames(e, add));
  else if (node.type === "AssignmentPattern") declNames(node.left, add);
  else if (node.type === "RestElement") declNames(node.argument, add);
}

const isGlobalTarget = o => !o || (o.type === "Identifier" && ["document", "window", "globalThis", "self"].includes(o.name));
function keyLiterals(node, file, acc) {
  if (!node || typeof node !== "object") return;
  if (node.type === "BinaryExpression" && /^[!=]==?$/.test(node.operator)) {
    for (const [a, b] of [[node.left, node.right], [node.right, node.left]]) {
      if (a.type === "MemberExpression" && !a.computed && ["key", "code"].includes(a.property.name) && b.type === "Literal" && typeof b.value === "string")
        acc.push({ file, line: node.loc.start.line, key: b.value });
    }
  }
  for (const [, c] of children(node)) keyLiterals(c, file, acc);
}
function findGlobalKeydown(node, file) {
  if (!node || typeof node !== "object") return;
  if (node.type === "CallExpression") {
    const c = node.callee;
    const isAdd = (c.type === "Identifier" && c.name === "addEventListener")
      || (c.type === "MemberExpression" && !c.computed && c.property.name === "addEventListener" && isGlobalTarget(c.object));
    if (isAdd && node.arguments[0]?.type === "Literal" && node.arguments[0].value === "keydown" && node.arguments[1])
      keyLiterals(node.arguments[1], file, out.globalKeys);
  }
  if (node.type === "AssignmentExpression" && node.left.type === "MemberExpression" && !node.left.computed
      && node.left.property.name === "onkeydown" && isGlobalTarget(node.left.object))
    keyLiterals(node.right, file, out.globalKeys);
  for (const [, c] of children(node)) findGlobalKeydown(c, file);
}

const LOOPS = new Set(["ForStatement", "ForOfStatement", "ForInStatement", "WhileStatement", "DoWhileStatement"]);
// 배열 메서드에 바로 넘긴 콜백은 그 자리에서 여러 번 돈다 → 반복으로 본다 (이벤트 핸들러·나중에 부르는 함수는 아님)
const ITER = new Set(["forEach", "map", "filter", "some", "every", "find", "findIndex", "reduce", "flatMap"]);
function loopCalls(node, file, inLoop, runsNow = false) {
  if (!node || typeof node !== "object") return;
  if ((FN.has(node.type) && !runsNow) || node.type === "ClassBody") inLoop = false;  // 함수 본문은 부를 때 실행 → 반복과 상관없음
  if (node.type === "CallExpression" && inLoop) out.loopCalls.push({ file, line: node.loc.start.line });
  const iterCall = node.type === "CallExpression" && node.callee.type === "MemberExpression" && !node.callee.computed
    && ITER.has(node.callee.property.name);
  for (const [k, c] of children(node)) {
    const once = LOOPS.has(node.type) && (k === "right" || k === "init");  // for…of의 대상·for의 초기식은 한 번만
    loopCalls(c, file, inLoop || (LOOPS.has(node.type) && !once), iterCall && k === "arguments");
  }
}

for (const f of process.argv.slice(2)) {
  const file = f.split(path.sep).join("/");
  let ast;
  try {
    ast = espree.parse(fs.readFileSync(f, "utf8"), { ecmaVersion: "latest", sourceType: "script", loc: true });
  } catch (e) {
    out.parseErrors.push({ file, line: e.lineNumber || 0, message: e.message });
    continue;
  }
  const d = (out.decls[file] = {});
  const add = (n, l) => { if (!(n in d)) d[n] = l; };
  for (const st of ast.body) {
    if (st.type === "FunctionDeclaration" || st.type === "ClassDeclaration") add(st.id.name, st.loc.start.line);
    if (st.type === "VariableDeclaration") st.declarations.forEach(x => declNames(x.id, add));
    if (st.type !== "FunctionDeclaration") refs(st, file);
  }
  findGlobalKeydown(ast, file);
  loopCalls(ast, file, false);
}
process.stdout.write(JSON.stringify(out));
