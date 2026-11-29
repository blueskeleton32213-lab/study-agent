// 서버 호출 api() 와 인터넷 끊김 처리 (모바일 앱에선 여기서 서버 주소를 바꾼다)
// 인터넷이 없으면 AI CLI가 답 없이 재시도만 해서 무한 로딩 → 보내기 전에 막고, 답하는 중에 끊기면 멈춘다 (서버도 한 번 더 확인)
const OFFLINE = "인터넷에 연결되어 있지 않아요. 인터넷을 연결해서 사용해주세요.";
const AI_PATHS = ["/api/chat", "/api/quiz/generate", "/api/studio/generate", "/api/quiz/grade", "/api/quiz/websolve"];
const errText = (prefix, e) => e.message === OFFLINE ? OFFLINE : prefix + e.message;
addEventListener("offline", () => {
  fetch("/api/stop", { method: "POST", headers: { "X-Study-App": "1" }, body: "{}" }).catch(() => {});
  toast(OFFLINE, 4000);
});
async function api(path, opts = {}) {
  if (AI_PATHS.includes(path) && !navigator.onLine) throw new Error(OFFLINE);
  const res = await fetch(path, { ...opts, headers: { "X-Study-App": "1", ...(opts.headers || {}) } });
  if (!res.ok && !(opts.stream)) {
    let msg = res.statusText; try { msg = (await res.json()).error || msg; } catch {}
    throw new Error(msg);
  }
  return res;
}
